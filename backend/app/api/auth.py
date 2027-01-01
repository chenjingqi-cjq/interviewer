"""账号体系接口：注册登录、游客、手机验证码、微信、会话与账号注销。"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from pydantic import BaseModel, Field

from ..config import app_base_url, get_env
from ..db import db_session
from ..models import error_response
from ..services.audit import write_audit
from ..services.cascade import purge_recordings
from ..services.settings import as_bool, as_int, get_setting
from ..services.auth import (
    LOGIN_LOCK_MINUTES,
    PHONE_PATTERN,
    AuthError,
    clear_login_failures,
    create_session,
    hash_password,
    hash_token,
    issue_code,
    login_lock_seconds,
    record_login_failure,
    resolve_session,
    verify_code,
    verify_password,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])

_IP_LOCK = threading.Lock()
_IP_HITS: dict[str, list[float]] = {}
_IP_BUCKET_SOFT_CAP = 5000


def _ip_limited(request: Request, scope: str, limit: int, window_seconds: int = 60):
    """认证入口的 IP 级限流：阻止撞库、批量建号与验证码轰炸。"""
    host = request.client.host if request.client else "unknown"
    key = f"{scope}:{host}"
    now = time.time()
    with _IP_LOCK:
        hits = [item for item in _IP_HITS.get(key, []) if item > now - window_seconds]
        if len(hits) >= limit:
            _IP_HITS[key] = hits
            return error_response("RATE_LIMITED", "操作过于频繁，请稍后再试", 429)
        hits.append(now)
        _IP_HITS[key] = hits
        if len(_IP_HITS) > _IP_BUCKET_SOFT_CAP:
            for extra_key in list(_IP_HITS):
                bucket = _IP_HITS.get(extra_key) or []
                if not bucket or bucket[-1] <= now - window_seconds * 5:
                    _IP_HITS.pop(extra_key, None)
    return None

DEFAULT_GUEST_LIMIT = 2
GUEST_COOKIE_NAME = "teae_guest_id"
GUEST_COOKIE_MAX_AGE = 180 * 24 * 60 * 60
GUEST_IP_DAILY_LIMIT_DEFAULT = 20
PHONE_CODE_PURPOSES = ("login", "bind")
CLAIM_TABLES = (
    "resumes",
    "interviews",
    "batches",
    "screenings",
    "training_plans",
    "recordings",
    "resume_analysis",
    "notifications",
    "job_templates",
)


def _guest_device_hash(token: str) -> str:
    """对浏览器里的随机游客凭据做不可逆摘要，不把原值写入数据库。"""
    salt = get_env("GUEST_IDENTITY_SALT", "teae-guest-v1")
    return hashlib.sha256(f"{salt}:device:{token}".encode("utf-8")).hexdigest()


def _guest_ip_hash(request: Request) -> str:
    """仅保存带盐摘要；本机反代通过 X-Forwarded-For 透传访客地址。"""
    host = request.client.host if request.client else "unknown"
    if host in ("127.0.0.1", "::1"):
        forwarded = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
        if forwarded:
            host = forwarded
    salt = get_env("GUEST_IDENTITY_SALT", "teae-guest-v1")
    return hashlib.sha256(f"{salt}:ip:{host}".encode("utf-8")).hexdigest()


WECHAT_STATE_TTL_SECONDS = 300
WECHAT_TICKET_TTL_SECONDS = 60
WECHAT_TICKET_COOKIE = "teae_wx_ticket"
# 面试功能授权：音视频采集 / AI 评估，无记录视为未授予，可独立撤回。
# 注意：隐私政策（privacy）属于法律协议层面，由 LEGAL_CONSENT_TYPES 与 legal gate
# 统一管理，不在此列——避免撤回面试功能授权时意外导致法律协议同意失效。
CONSENT_TYPES = ("av_capture", "ai_eval")
CONSENT_VERSION = "v1.0"

# 法律文件：用户协议与隐私政策必须同意后才能使用产品。
# 修改协议正文时必须同步提升 TERMS_VERSION，已同意旧版本的用户会被要求重新同意。
TERMS_VERSION = "v1.3"
LEGAL_UPDATED_AT = "2026-11-22"
LEGAL_CONSENT_TYPES = ("terms", "privacy")
LEGAL_DOCUMENTS = (
    ("terms", "用户协议"),
    ("privacy", "隐私政策"),
    ("compliance", "合规与合法性声明"),
)
# 未同意协议时仍可访问的接口前缀：读取状态、提交同意、退出登录。
LEGAL_EXEMPT_PREFIXES = ("/api/auth/",)


class LegalConsentRequired(Exception):
    """未同意用户协议与隐私政策时抛出，由全局异常处理器转为 403 TERMS_REQUIRED。"""


class RegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=20)
    password: str = Field(min_length=6, max_length=32)
    nickname: str | None = None
    # 必须显式同意《用户协议》与《隐私政策》才能注册。
    agree_terms: bool = False
    terms_version: str = ""


class LoginRequest(BaseModel):
    username: str = ""
    password: str = ""
    agree_terms: bool = False
    terms_version: str = ""


class GuestRequest(BaseModel):
    agree_terms: bool = False
    terms_version: str = ""


class LegalAcceptRequest(BaseModel):
    agree: bool = False
    terms_version: str = ""


class ClaimRequest(BaseModel):
    guest_token: str = ""


class ProfileRequest(BaseModel):
    nickname: str | None = None
    phone: str | None = None
    code: str | None = None


class PhoneCodeRequest(BaseModel):
    phone: str = ""
    purpose: str = "login"


class PhoneLoginRequest(BaseModel):
    phone: str = ""
    code: str = ""
    agree_terms: bool = False
    terms_version: str = ""


class WechatRequest(BaseModel):
    code: str = ""


class WechatTicketRequest(BaseModel):
    ticket: str = ""


class AccountDeleteRequest(BaseModel):
    confirm: bool = False


class ConsentsRequest(BaseModel):
    consents: list[str] | str = []


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _bearer_token(request: Request) -> str:
    header = request.headers.get("authorization") or ""
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return ""


def current_user(request: Request) -> dict:
    """鉴权依赖：Authorization: Bearer <token>，失败统一返回 401 UNAUTHORIZED。

    业务接口额外校验《用户协议》《隐私政策》是否已同意；未同意时返回 403
    TERMS_REQUIRED，仅 /api/auth/ 下的状态查询、同意提交与退出登录放行。
    """
    token = _bearer_token(request)
    with db_session() as conn:
        user = resolve_session(conn, token)
        if user is not None and not _is_legal_exempt(request.url.path):
            if not _legal_state(conn, user["id"])["accepted"]:
                raise LegalConsentRequired()
    if user is None:
        raise HTTPException(status_code=401, detail="未登录或登录已失效")
    return dict(user)


def _load_user_permissions(user: dict) -> list[str]:
    """读取用户绑定的角色权限；未绑定角色时按旧 role 字段回退。"""
    # resolve_session 已 LEFT JOIN roles，优先使用 role_permissions
    raw = user.get("role_permissions")
    if raw is not None:
        try:
            import json as _json
            return _json.loads(raw) or []
        except Exception:
            return []
    role_id = user.get("role_id")
    if role_id:
        with db_session() as conn:
            row = conn.execute(
                "SELECT permissions_json FROM roles WHERE id = ?", (role_id,)
            ).fetchone()
        if row is not None:
            try:
                import json as _json
                return _json.loads(row["permissions_json"]) or []
            except Exception:
                return []
    # 旧数据回退：role=admin 视为拥有全部权限
    return ["*"] if user.get("role") == "admin" else []


def require_admin(request: Request) -> dict:
    """后台总闸：旧管理员或持有任一 RBAC 权限的角色都放行；细粒度权限由各路由校验。"""
    user = current_user(request)
    if user.get("role") != "admin" and not _load_user_permissions(user):
        raise HTTPException(status_code=403, detail="需要管理员权限")
    return user


def require_permission(permission: str, action: str = "edit"):
    """权限依赖：校验当前用户是否拥有指定模块权限。

    permission: 模块标识，如 templates / users / scoring。
    action: edit / view / create / delete，edit 为默认写权限。
    内置 admin 角色（permissions 含 "*"）直接放行；审计员角色仅允许 view。
    """
    def _checker(request: Request) -> dict:
        user = current_user(request)
        permissions = _load_user_permissions(user)
        if "*" in permissions:
            return user
        if action == "view":
            allowed = permission in permissions or f"{permission}:view" in permissions
        else:
            allowed = permission in permissions or f"{permission}:{action}" in permissions
        if not allowed:
            from ..services.audit import write_audit
            write_audit(
                user["id"],
                "rbac_deny",
                "permission",
                None,
                {"permission": permission, "action": action, "path": request.url.path},
            )
            raise HTTPException(status_code=403, detail="无权限执行此操作")
        return user

    return _checker


def require_permission_view(permission: str):
    return require_permission(permission, "view")


def optional_user(request: Request) -> dict | None:
    """可选鉴权依赖：匿名请求返回 None。"""
    token = _bearer_token(request)
    if not token:
        return None
    with db_session() as conn:
        user = resolve_session(conn, token)
    return dict(user) if user is not None else None


def _mask_phone(phone: str | None) -> str | None:
    phone = (phone or "").strip()
    if not phone:
        return None
    if len(phone) >= 7:
        return f"{phone[:3]}****{phone[-4:]}"
    return "****"


def _user_dict(row) -> dict:
    user = dict(row)
    return {
        "id": user["id"],
        "username": user["username"],
        "nickname": user["nickname"] or user["username"],
        "phone_masked": _mask_phone(user["phone"]),
        "role": user["role"],
        "is_guest": bool(user["is_guest"]),
        "created_at": user["created_at"],
        "pending_delete": user["status"] == "pending_delete",
        "delete_at": user.get("delete_at"),
        "permissions": _load_user_permissions(user),
    }


def _status_error(conn, user):
    """账号状态校验：正常/待注销放行；封禁到期自动解除；其余返回 403。

    返回错误响应时表示当前请求应直接终止；返回 None 表示可继续。
    """
    if user is None:
        return error_response("ACCOUNT_DISABLED", "账号不可用，请联系管理员", 403)
    if user["status"] in ("active", "pending_delete"):
        return None
    banned_until = user["banned_until"] if "banned_until" in user.keys() else None
    if banned_until:
        try:
            if datetime.fromisoformat(banned_until) <= datetime.now():
                conn.execute(
                    "UPDATE users SET status = 'active', ban_reason = NULL, "
                    "banned_at = NULL, banned_until = NULL WHERE id = ?",
                    (user["id"],),
                )
                return None
        except ValueError:
            pass
    reason = (user["ban_reason"] if "ban_reason" in user.keys() else "") or ""
    message = f"账号已被封禁：{reason}" if reason else "账号已被封禁，请联系管理员"
    if banned_until:
        message += f"（到期时间：{banned_until}）"
    return error_response("ACCOUNT_BANNED", message, 403)


def _is_legal_exempt(path: str) -> bool:
    return any(path.startswith(prefix) for prefix in LEGAL_EXEMPT_PREFIXES)


def _legal_state(conn, user_id: int) -> dict:
    """读取用户对当前版本《用户协议》《隐私政策》的同意状态。

    两份文件都必须在当前版本下处于已同意状态，任一被撤回都会要求重新同意。
    """
    rows = conn.execute(
        "SELECT consent_type, granted, version, granted_at FROM user_consents "
        "WHERE user_id = ? AND consent_type IN ('terms', 'privacy')",
        (user_id,),
    ).fetchall()
    by_type = {row["consent_type"]: row for row in rows}
    accepted = all(
        consent_type in by_type
        and by_type[consent_type]["granted"]
        and by_type[consent_type]["version"] == TERMS_VERSION
        for consent_type in LEGAL_CONSENT_TYPES
    )
    terms_row = by_type.get("terms")
    return {
        "terms_version": TERMS_VERSION,
        "updated_at": LEGAL_UPDATED_AT,
        "accepted": accepted,
        "accepted_at": terms_row["granted_at"] if accepted and terms_row else None,
        "documents": [
            {"key": key, "title": title, "version": TERMS_VERSION}
            for key, title in LEGAL_DOCUMENTS
        ],
    }


def _record_legal_consent(conn, user_id: int, request: Request | None = None) -> dict:
    """记录对《用户协议》《隐私政策》的同意（含版本与时间），并写入审计。"""
    now = _now()
    for consent_type in LEGAL_CONSENT_TYPES:
        conn.execute(
            "INSERT INTO user_consents "
            "(user_id, consent_type, granted, version, granted_at, revoked_at, created_at) "
            "VALUES (?, ?, 1, ?, ?, NULL, ?) "
            "ON CONFLICT(user_id, consent_type) DO UPDATE SET "
            "granted = 1, version = excluded.version, "
            "granted_at = excluded.granted_at, revoked_at = NULL",
            (user_id, consent_type, TERMS_VERSION, now, now),
        )
    write_audit(
        user_id,
        "legal_consent",
        "user",
        user_id,
        {
            "version": TERMS_VERSION,
            "documents": [key for key, _title in LEGAL_DOCUMENTS],
            "ip": request.client.host if request and request.client else None,
        },
        conn=conn,
    )
    return _legal_state(conn, user_id)


def _auth_error(exc: AuthError):
    return error_response(exc.code, exc.message, exc.status_code)


def _unique_username(conn, prefix: str, suffix_len: int) -> str:
    for _ in range(30):
        suffix = (
            f"{secrets.randbelow(10 ** suffix_len):0{suffix_len}d}"
            if suffix_len <= 4
            else secrets.token_hex(suffix_len // 2)
        )
        candidate = f"{prefix}{suffix}"
        exists = conn.execute(
            "SELECT 1 FROM users WHERE username = ?", (candidate,)
        ).fetchone()
        if not exists:
            return candidate
    return f"{prefix}{secrets.token_hex(4)}"


def _session_payload(conn, user_id: int, request: Request) -> dict:
    session = create_session(conn, user_id, request.headers.get("user-agent"))
    return {"token": session["token"], "expires_at": session["expires_at"]}


def _parse_ts(value) -> datetime | None:
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def _wechat_credentials(kind: str) -> tuple[str, str]:
    keys = {
        "mini": ("WECHAT_APPID", "WECHAT_SECRET"),
        "open": ("WECHAT_OPEN_APPID", "WECHAT_OPEN_SECRET"),
        "mp": ("WECHAT_MP_APPID", "WECHAT_MP_SECRET"),
    }
    appid_key, secret_key = keys[kind]
    return get_env(appid_key), get_env(secret_key)


def _login_redirect(params: dict[str, str]) -> RedirectResponse:
    query = urllib.parse.urlencode(params)
    return RedirectResponse(f"{app_base_url()}/#/login?{query}", status_code=302)


def _wechat_failure() -> RedirectResponse:
    return _login_redirect({"wx_error": "WECHAT_AUTH_FAILED"})


def _wechat_callback_url(kind: str) -> str:
    return f"{app_base_url()}/api/auth/wechat/{kind}/callback"


def _create_state(conn, app: str, redirect: str) -> str:
    state = secrets.token_urlsafe(24)
    conn.execute(
        "INSERT INTO oauth_states (state, app, redirect_uri, created_at, used) "
        "VALUES (?, ?, ?, ?, 0)",
        (state, app, (redirect or "")[:2000], _now()),
    )
    return state


def _consume_state(conn, state: str, app: str) -> bool:
    """校验并消费一次性 state：必须存在、未使用且创建时间不超过 5 分钟。"""
    state = (state or "").strip()
    if not state:
        return False
    row = conn.execute(
        "SELECT id, created_at FROM oauth_states "
        "WHERE state = ? AND app = ? AND used = 0",
        (state, app),
    ).fetchone()
    if row is None:
        return False
    created_at = _parse_ts(row["created_at"])
    if (
        created_at is None
        or (datetime.now() - created_at).total_seconds() > WECHAT_STATE_TTL_SECONDS
    ):
        return False
    conn.execute("UPDATE oauth_states SET used = 1 WHERE id = ?", (row["id"],))
    return True


def _wechat_access_token(appid: str, secret: str, code: str) -> dict | None:
    query = urllib.parse.urlencode(
        {
            "appid": appid,
            "secret": secret,
            "code": code,
            "grant_type": "authorization_code",
        }
    )
    try:
        with urllib.request.urlopen(
            f"https://api.weixin.qq.com/sns/oauth2/access_token?{query}", timeout=5
        ) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception:  # noqa: BLE001 - 外部服务异常统一视作授权失败
        return None
    if not isinstance(data, dict) or data.get("errcode") or not data.get("openid"):
        return None
    return data


def _find_or_create_wechat_user(conn, openid: str, unionid: str):
    """unionid 优先匹配，其次 openid，最后新建 wx_ 账号。"""
    user = None
    if unionid:
        user = conn.execute(
            "SELECT * FROM users WHERE wechat_unionid = ?", (unionid,)
        ).fetchone()
    if user is None:
        user = conn.execute(
            "SELECT * FROM users WHERE wechat_openid = ?", (openid,)
        ).fetchone()
    if user is None:
        username = _unique_username(conn, "wx_", 8)
        cursor = conn.execute(
            "INSERT INTO users (username, password_hash, nickname, role, status, "
            "is_guest, wechat_openid, wechat_unionid, created_at, last_login_at) "
            "VALUES (?, NULL, '微信用户', 'candidate', 'active', 0, ?, ?, ?, ?)",
            (username, openid, unionid or None, _now(), _now()),
        )
        return conn.execute(
            "SELECT * FROM users WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()

    updates: list[str] = []
    params: list[object] = []
    if openid and not user["wechat_openid"]:
        taken = conn.execute(
            "SELECT 1 FROM users WHERE wechat_openid = ? AND id != ?",
            (openid, user["id"]),
        ).fetchone()
        if not taken:
            updates.append("wechat_openid = ?")
            params.append(openid)
    if unionid and not user["wechat_unionid"]:
        updates.append("wechat_unionid = ?")
        params.append(unionid)
    if updates:
        params.append(user["id"])
        conn.execute(
            f"UPDATE users SET {', '.join(updates)} WHERE id = ?", params
        )
        user = conn.execute(
            "SELECT * FROM users WHERE id = ?", (user["id"],)
        ).fetchone()
    return user


def _issue_wechat_ticket(conn, user_id: int) -> str:
    ticket = secrets.token_urlsafe(32)
    conn.execute(
        "INSERT INTO oauth_tickets (ticket, user_id, created_at, used) "
        "VALUES (?, ?, ?, 0)",
        (ticket, user_id, _now()),
    )
    return ticket


def _handle_wechat_callback(kind: str, code: str, state: str, request: Request) -> RedirectResponse:
    appid, secret = _wechat_credentials(kind)
    if not appid or not secret:
        return _wechat_failure()
    with db_session() as conn:
        if not _consume_state(conn, state, kind):
            return _wechat_failure()
        code = (code or "").strip()
        if not code:
            return _wechat_failure()
        data = _wechat_access_token(appid, secret, code)
        if data is None:
            return _wechat_failure()
        openid = (data.get("openid") or "").strip()
        unionid = (data.get("unionid") or "").strip()
        if not openid:
            return _wechat_failure()
        user = _find_or_create_wechat_user(conn, openid, unionid)
        if user is None or user["status"] not in ("active", "pending_delete"):
            return _wechat_failure()
        conn.execute(
            "UPDATE users SET last_login_at = ? WHERE id = ?", (_now(), user["id"])
        )
        ticket = _issue_wechat_ticket(conn, int(user["id"]))
    response = _login_redirect({"wx_ticket": ticket})
    # 票只能在这个浏览器换取会话，阻止把攻击者自己的 ticket 链接发给受害者。
    response.set_cookie(
        WECHAT_TICKET_COOKIE,
        hashlib.sha256(ticket.encode("utf-8")).hexdigest(),
        max_age=WECHAT_TICKET_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        secure=app_base_url().startswith("https://"),
        path="/api/auth/wechat",
    )
    return response


@router.post("/register")
def register(payload: RegisterRequest, request: Request):
    limited = _ip_limited(request, "register", 10)
    if limited is not None:
        return limited
    username = payload.username.strip()
    if not username:
        return error_response("INVALID_ARGUMENT", "用户名不能为空", 422)
    if not payload.agree_terms:
        return error_response(
            "TERMS_REQUIRED", "请先阅读并同意《用户协议》与《隐私政策》", 422
        )
    # Agent API 的内部账号使用 agent_ 前缀，普通注册不允许抢占。
    if username.lower().startswith("agent_"):
        return error_response("USERNAME_UNAVAILABLE", "该用户名不可用", 409)
    nickname = (payload.nickname or "").strip() or username
    with db_session() as conn:
        if not as_bool(get_setting(conn, "allow_register"), True):
            return error_response(
                "REGISTER_DISABLED", "管理员已暂停新账号注册，请稍后再试", 403
            )
        exists = conn.execute(
            "SELECT 1 FROM users WHERE username = ?", (username,)
        ).fetchone()
        if exists:
            # 与保留用户名返回同一错误，减少账号枚举信息。
            return error_response("USERNAME_UNAVAILABLE", "该用户名不可用", 409)
        cursor = conn.execute(
            "INSERT INTO users (username, password_hash, nickname, role, status, "
            "is_guest, created_at, last_login_at) "
            "VALUES (?, ?, ?, 'candidate', 'active', 0, ?, ?)",
            (username, hash_password(payload.password), nickname, _now(), _now()),
        )
        user_id = int(cursor.lastrowid)
        legal = _record_legal_consent(conn, user_id, request)
        session = _session_payload(conn, user_id, request)
        user = conn.execute(
            "SELECT * FROM users WHERE id = ?", (user_id,)
        ).fetchone()
    return {**session, "user": _user_dict(user), "legal": legal}


@router.post("/login")
def login(payload: LoginRequest, request: Request):
    limited = _ip_limited(request, "login", 20)
    if limited is not None:
        return limited
    username = (payload.username or "").strip()
    with db_session() as conn:
        user = conn.execute(
            "SELECT * FROM users WHERE username = ?", (username,)
        ).fetchone()
        if user is None:
            write_audit(
                None, "login_failed", "user", None,
                {"username": username[:32], "reason": "not_found"}, conn=conn,
            )
            return error_response("INVALID_CREDENTIALS", "用户名或密码错误", 401)
        lock_seconds = login_lock_seconds(conn, user["id"])
        if lock_seconds > 0:
            write_audit(
                user["id"], "login_blocked", "user", user["id"],
                {"remaining_seconds": lock_seconds}, conn=conn,
            )
            return error_response(
                "ACCOUNT_LOCKED",
                f"登录失败次数过多，请 {max(1, lock_seconds // 60)} 分钟后再试",
                429,
            )
        if not verify_password(payload.password, user["password_hash"]):
            locked_for = record_login_failure(conn, user["id"])
            write_audit(
                user["id"], "login_failed", "user", user["id"],
                {"locked": bool(locked_for)}, conn=conn,
            )
            if locked_for:
                return error_response(
                    "ACCOUNT_LOCKED",
                    f"登录失败次数过多，请 {LOGIN_LOCK_MINUTES} 分钟后再试",
                    429,
                )
            return error_response("INVALID_CREDENTIALS", "用户名或密码错误", 401)
        status_error = _status_error(conn, user)
        if status_error is not None:
            return status_error
        clear_login_failures(conn, user["id"])
        legal = _legal_state(conn, user["id"])
        if not legal["accepted"]:
            if not payload.agree_terms:
                return error_response(
                    "TERMS_REQUIRED", "请先阅读并同意《用户协议》与《隐私政策》", 403
                )
            legal = _record_legal_consent(conn, user["id"], request)
        conn.execute(
            "UPDATE users SET last_login_at = ? WHERE id = ?", (_now(), user["id"])
        )
        session = _session_payload(conn, user["id"], request)
        user = conn.execute(
            "SELECT * FROM users WHERE id = ?", (user["id"],)
        ).fetchone()
    return {
        **session,
        "user": _user_dict(user),
        "legal": legal,
        "pending_delete": user["status"] == "pending_delete",
        "delete_at": user["delete_at"] if "delete_at" in user.keys() else None,
    }


@router.post("/guest")
def guest_login(request: Request, response: Response, payload: GuestRequest | None = None):
    limited = _ip_limited(request, "guest", 10)
    if limited is not None:
        return limited
    now = _now()
    token = (request.cookies.get(GUEST_COOKIE_NAME) or "").strip()
    if len(token) < 20 or len(token) > 128:
        token = ""
    with db_session() as conn:
        if not as_bool(get_setting(conn, "allow_guest"), True):
            return error_response(
                "GUEST_DISABLED", "管理员已暂停游客体验，请注册账号后使用", 403
            )
        user = None
        if token:
            device_hash = _guest_device_hash(token)
            user = conn.execute(
                "SELECT * FROM users WHERE guest_device_hash = ? AND is_guest = 1 "
                "AND status = 'active' ORDER BY id DESC LIMIT 1",
                (device_hash,),
            ).fetchone()
        if user is None:
            if not token:
                token = secrets.token_urlsafe(32)
            device_hash = _guest_device_hash(token)
            ip_hash = _guest_ip_hash(request)
            ip_limit = as_int(
                get_setting(conn, "guest_ip_daily_limit"), GUEST_IP_DAILY_LIMIT_DEFAULT
            )
            if ip_limit > 0:
                since = (datetime.now() - timedelta(hours=24)).isoformat(timespec="seconds")
                recent = conn.execute(
                    "SELECT COUNT(*) FROM users WHERE is_guest = 1 AND guest_ip_hash = ? "
                    "AND created_at >= ?",
                    (ip_hash, since),
                ).fetchone()[0]
                if recent >= ip_limit:
                    return error_response(
                        "GUEST_IP_LIMIT_REACHED",
                        "本网络今日游客体验次数已达上限，请登录账号继续练习",
                        429,
                    )
            username = _unique_username(conn, "guest_", 8)
            cursor = conn.execute(
                "INSERT INTO users (username, password_hash, nickname, role, status, "
                "is_guest, created_at, last_login_at, guest_device_hash, guest_ip_hash) "
                "VALUES (?, NULL, '游客', 'candidate', 'active', 1, ?, ?, ?, ?)",
                (username, now, now, device_hash, ip_hash),
            )
            user_id = int(cursor.lastrowid)
        else:
            user_id = int(user["id"])
            conn.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (now, user_id))
        # 游客同样必须先同意协议，否则业务接口会被 403 TERMS_REQUIRED 拦截。
        legal = (
            _record_legal_consent(conn, user_id, request)
            if payload and payload.agree_terms
            else _legal_state(conn, user_id)
        )
        session = _session_payload(conn, user_id, request)
        user = conn.execute(
            "SELECT * FROM users WHERE id = ?", (user_id,)
        ).fetchone()
    response.set_cookie(
        GUEST_COOKIE_NAME,
        token,
        max_age=GUEST_COOKIE_MAX_AGE,
        path="/",
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
    )
    return {**session, "user": _user_dict(user), "legal": legal}


@router.get("/legal")
def legal_documents():
    """公开接口：返回法律文件版本信息，前端据此展示与校验。"""
    return {
        "terms_version": TERMS_VERSION,
        "updated_at": LEGAL_UPDATED_AT,
        "documents": [
            {"key": key, "title": title, "version": TERMS_VERSION}
            for key, title in LEGAL_DOCUMENTS
        ],
    }


@router.post("/legal/accept")
def accept_legal(payload: LegalAcceptRequest, request: Request, user: dict = Depends(current_user)):
    """记录同意《用户协议》《隐私政策》；协议版本已更新时要求刷新重读。"""
    if not payload.agree:
        return error_response("INVALID_ARGUMENT", "需勾选同意后才能继续使用", 422)
    if payload.terms_version and payload.terms_version != TERMS_VERSION:
        return error_response(
            "LEGAL_VERSION_CHANGED", "协议已更新，请刷新页面重新阅读后同意", 409
        )
    with db_session() as conn:
        legal = _record_legal_consent(conn, user["id"], request)
    return {"legal": legal}


@router.post("/claim")
def claim_guest_data(payload: ClaimRequest, user: dict = Depends(current_user)):
    if user.get("is_guest"):
        return error_response("FORBIDDEN", "游客账号不能合并数据，请先登录正式账号", 403)
    guest_token = (payload.guest_token or "").strip()
    with db_session() as conn:
        session_row = conn.execute(
            "SELECT * FROM sessions WHERE token = ? AND revoked = 0 "
            "AND expires_at > ?",
            (hash_token(guest_token), _now()),
        ).fetchone()
        if session_row is None:
            return error_response("NOT_FOUND", "游客会话不存在或已合并", 404)
        guest = conn.execute(
            "SELECT * FROM users WHERE id = ?", (session_row["user_id"],)
        ).fetchone()
        if (
            guest is None
            or not guest["is_guest"]
            or guest["status"] != "active"
            or guest["id"] == user["id"]
        ):
            return error_response("NOT_FOUND", "游客会话不存在或已合并", 404)
        claimed = {}
        for table in CLAIM_TABLES:
            cursor = conn.execute(
                f"UPDATE {table} SET user_id = ? WHERE user_id = ?",
                (user["id"], guest["id"]),
            )
            claimed[table] = cursor.rowcount
        conn.execute(
            "UPDATE users SET status = 'merged' WHERE id = ?", (guest["id"],)
        )
        conn.execute(
            "UPDATE sessions SET revoked = 1 WHERE user_id = ?", (guest["id"],)
        )
    return {
        "claimed": {
            "resumes": claimed.get("resumes", 0),
            "interviews": claimed.get("interviews", 0),
        }
    }


@router.post("/logout")
def logout(request: Request, _user: dict = Depends(current_user)):
    token = _bearer_token(request)
    with db_session() as conn:
        conn.execute(
            "UPDATE sessions SET revoked = 1 WHERE token = ?",
            (hash_token(token),),
        )
    return Response(status_code=204)


@router.post("/logout-all")
def logout_all(user: dict = Depends(current_user)):
    with db_session() as conn:
        conn.execute(
            "UPDATE sessions SET revoked = 1 WHERE user_id = ?", (user["id"],)
        )
    return Response(status_code=204)


def _consent_rows(conn, user_id: int) -> dict:
    rows = conn.execute(
        "SELECT * FROM user_consents WHERE user_id = ?", (user_id,)
    ).fetchall()
    return {row["consent_type"]: row for row in rows}


def av_capture_revoked(conn, user_id: int) -> bool:
    """用户是否明确撤回过音视频采集授权（未授权过的历史用户不在此列）。"""
    row = conn.execute(
        "SELECT granted FROM user_consents "
        "WHERE user_id = ? AND consent_type = 'av_capture'",
        (user_id,),
    ).fetchone()
    return row is not None and int(row["granted"] or 0) == 0


def _consent_item(consent_type: str, row) -> dict:
    return {
        "consent_type": consent_type,
        "granted": bool(row["granted"]) if row else False,
        "version": (row["version"] if row else None) or CONSENT_VERSION,
        "granted_at": row["granted_at"] if row else None,
        "revoked_at": row["revoked_at"] if row else None,
    }


def _consent_summary(conn, user_id: int) -> dict:
    rows = _consent_rows(conn, user_id)
    return {
        consent_type: bool(rows[consent_type]["granted"])
        if consent_type in rows
        else False
        for consent_type in CONSENT_TYPES
    }


@router.get("/consents")
def list_consents(user: dict = Depends(current_user)):
    """当前用户各采集/评估授权项的状态：无记录视为未授予。"""
    with db_session() as conn:
        rows = _consent_rows(conn, user["id"])
    return {
        "items": [
            _consent_item(consent_type, rows.get(consent_type))
            for consent_type in CONSENT_TYPES
        ]
    }


@router.post("/consents")
def grant_consents(payload: ConsentsRequest, user: dict = Depends(current_user)):
    """授予授权：支持单项或列表，重复授予幂等 upsert。"""
    items = (
        [payload.consents] if isinstance(payload.consents, str) else payload.consents
    )
    consent_types = [str(item).strip() for item in items if str(item).strip()]
    if not consent_types:
        return error_response("INVALID_ARGUMENT", "consents 不能为空", 422)
    invalid = [item for item in consent_types if item not in CONSENT_TYPES]
    if invalid:
        return error_response(
            "INVALID_ARGUMENT",
            f"不支持的授权类型：{', '.join(invalid)}",
            422,
        )
    now = _now()
    with db_session() as conn:
        for consent_type in dict.fromkeys(consent_types):
            conn.execute(
                "INSERT INTO user_consents (user_id, consent_type, granted, version, "
                "granted_at, revoked_at, created_at) VALUES (?, ?, 1, ?, ?, NULL, ?) "
                "ON CONFLICT(user_id, consent_type) DO UPDATE SET granted = 1, "
                "granted_at = excluded.granted_at, revoked_at = NULL",
                (user["id"], consent_type, CONSENT_VERSION, now, now),
            )
        rows = _consent_rows(conn, user["id"])
    return {
        "items": [
            _consent_item(consent_type, rows.get(consent_type))
            for consent_type in CONSENT_TYPES
        ]
    }


@router.post("/consents/{consent_type}/revoke")
def revoke_consent(consent_type: str, user: dict = Depends(current_user)):
    """撤销授权：保留记录并置 granted=0，未授予过的类型按未授予处理。

    撤回音视频采集授权时连带删除该用户已存录像：授权基础没了，人脸与声音
    就不该继续留在服务器上。
    """
    if consent_type not in CONSENT_TYPES:
        return error_response("INVALID_ARGUMENT", "不支持的授权类型", 422)
    now = _now()
    with db_session() as conn:
        conn.execute(
            "INSERT INTO user_consents (user_id, consent_type, granted, version, "
            "granted_at, revoked_at, created_at) VALUES (?, ?, 0, ?, NULL, ?, ?) "
            "ON CONFLICT(user_id, consent_type) DO UPDATE SET granted = 0, "
            "revoked_at = excluded.revoked_at",
            (user["id"], consent_type, CONSENT_VERSION, now, now),
        )
        recordings_deleted = 0
        if consent_type == "av_capture":
            recordings_deleted = purge_recordings(conn, "user_id = ?", (user["id"],))
        rows = _consent_rows(conn, user["id"])
    item = _consent_item(consent_type, rows.get(consent_type))
    item["recordings_deleted"] = recordings_deleted
    return item


@router.get("/me")
def me(user: dict = Depends(current_user)):
    with db_session() as conn:
        used = conn.execute(
            "SELECT COUNT(*) FROM interviews WHERE user_id = ?", (user["id"],)
        ).fetchone()[0]
        consents = _consent_summary(conn, user["id"])
        legal = _legal_state(conn, user["id"])
        guest_limit = as_int(get_setting(conn, "guest_interview_limit"), DEFAULT_GUEST_LIMIT)
    return {
        "user": _user_dict(user),
        "auth": {"guest_limit": guest_limit, "guest_used": int(used)},
        "pending_delete": user.get("status") == "pending_delete",
        "delete_at": user.get("delete_at"),
        "consents": consents,
        "legal": legal,
    }


@router.patch("/profile")
def update_profile(payload: ProfileRequest, user: dict = Depends(current_user)):
    nickname = None
    if payload.nickname is not None:
        nickname = payload.nickname.strip()
        if not nickname:
            return error_response("INVALID_ARGUMENT", "昵称不能为空", 422)
        if len(nickname) > 30:
            return error_response("INVALID_ARGUMENT", "昵称最多 30 个字符", 422)

    with db_session() as conn:
        updates: list[str] = []
        params: list[object] = []
        if nickname is not None:
            updates.append("nickname = ?")
            params.append(nickname)
        if payload.phone is not None:
            phone = payload.phone.strip()
            if not PHONE_PATTERN.match(phone):
                return error_response("INVALID_ARGUMENT", "请输入正确的 11 位手机号", 422)
            if not (payload.code or "").strip():
                return error_response(
                    "INVALID_ARGUMENT", "修改手机号需先获取并填写验证码", 422
                )
            try:
                verify_code(conn, phone, payload.code or "", "bind")
            except AuthError as exc:
                return _auth_error(exc)
            taken = conn.execute(
                "SELECT 1 FROM users WHERE phone = ? AND id != ?",
                (phone, user["id"]),
            ).fetchone()
            if taken:
                return error_response("PHONE_TAKEN", "该手机号已绑定其他账号", 409)
            updates.append("phone = ?")
            params.append(phone)
        if not updates:
            return error_response("INVALID_ARGUMENT", "没有需要修改的资料", 422)
        params.append(user["id"])
        conn.execute(
            f"UPDATE users SET {', '.join(updates)} WHERE id = ?", params
        )
        row = conn.execute(
            "SELECT * FROM users WHERE id = ?", (user["id"],)
        ).fetchone()
    return {"user": _user_dict(row)}


@router.post("/phone/code")
def send_phone_code(payload: PhoneCodeRequest, request: Request):
    limited = _ip_limited(request, "phone_code", 10)
    if limited is not None:
        return limited
    purpose = (payload.purpose or "login").strip()
    if purpose not in PHONE_CODE_PURPOSES:
        return error_response(
            "INVALID_ARGUMENT", "purpose 仅支持 login / bind", 422
        )
    with db_session() as conn:
        try:
            issued = issue_code(conn, payload.phone, purpose)
        except AuthError as exc:
            return _auth_error(exc)
    response = {
        "expires_in": issued["expires_in"],
        "retry_after": issued["retry_after"],
        # 仓库里没有短信服务商实现：没配 SMS_PROVIDER 就是发不出去，
        # 前端据此不能说「请留意手机短信」。
        "sms_delivered": bool(get_env("SMS_PROVIDER")),
    }
    if os.environ.get("DEBUG") == "1":
        # 仅本地调试模式回显验证码，生产环境必须通过短信通道下发。
        response["dev_code"] = issued["code"]
    return response


@router.post("/phone/login")
def phone_login(payload: PhoneLoginRequest, request: Request):
    limited = _ip_limited(request, "phone_login", 20)
    if limited is not None:
        return limited
    phone = (payload.phone or "").strip()
    with db_session() as conn:
        try:
            verify_code(conn, phone, payload.code or "", "login")
        except AuthError as exc:
            return _auth_error(exc)
        user = conn.execute(
            "SELECT * FROM users WHERE phone = ?", (phone,)
        ).fetchone()
        if user is None:
            username = _unique_username(conn, f"u_{phone[-4:]}_", 4)
            cursor = conn.execute(
                "INSERT INTO users (username, password_hash, phone, nickname, role, "
                "status, is_guest, created_at, last_login_at) "
                "VALUES (?, NULL, ?, ?, 'candidate', 'active', 0, ?, ?)",
                (username, phone, f"用户{phone[-4:]}", _now(), _now()),
            )
            user = conn.execute(
                "SELECT * FROM users WHERE id = ?", (cursor.lastrowid,)
            ).fetchone()
        status_error = _status_error(conn, user)
        if status_error is not None:
            return status_error
        legal = _legal_state(conn, user["id"])
        if not legal["accepted"]:
            if not payload.agree_terms:
                return error_response(
                    "TERMS_REQUIRED", "请先阅读并同意《用户协议》与《隐私政策》", 403
                )
            legal = _record_legal_consent(conn, user["id"], request)
        conn.execute(
            "UPDATE users SET last_login_at = ? WHERE id = ?", (_now(), user["id"])
        )
        session = _session_payload(conn, user["id"], request)
        user = conn.execute(
            "SELECT * FROM users WHERE id = ?", (user["id"],)
        ).fetchone()
    return {**session, "user": _user_dict(user), "legal": legal}


@router.post("/wechat")
def wechat_login(payload: WechatRequest, request: Request):
    appid, secret = _wechat_credentials("mini")
    if not appid or not secret:
        return error_response(
            "WECHAT_NOT_CONFIGURED",
            "当前环境未开通微信登录，请使用账号或手机号登录",
            501,
        )
    code = (payload.code or "").strip()
    if not code:
        return error_response("INVALID_ARGUMENT", "缺少微信授权 code", 422)
    query = urllib.parse.urlencode(
        {
            "appid": appid,
            "secret": secret,
            "js_code": code,
            "grant_type": "authorization_code",
        }
    )
    try:
        with urllib.request.urlopen(
            f"https://api.weixin.qq.com/sns/jscode2session?{query}", timeout=5
        ) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception:  # noqa: BLE001 - 外部服务异常统一降级
        return error_response("WECHAT_ERROR", "微信登录服务暂不可用，请稍后再试", 502)
    openid = ((data or {}).get("openid") or "").strip()
    unionid = ((data or {}).get("unionid") or "").strip()
    if not openid:
        return error_response("WECHAT_AUTH_FAILED", "微信授权失败，请重试", 401)
    with db_session() as conn:
        user = _find_or_create_wechat_user(conn, openid, unionid)
        if user is None:
            return error_response("ACCOUNT_DISABLED", "账号不可用，请联系管理员", 403)
        status_error = _status_error(conn, user)
        if status_error is not None:
            return status_error
        conn.execute(
            "UPDATE users SET last_login_at = ? WHERE id = ?", (_now(), user["id"])
        )
        session = _session_payload(conn, user["id"], request)
        legal = _legal_state(conn, user["id"])
        user = conn.execute(
            "SELECT * FROM users WHERE id = ?", (user["id"],)
        ).fetchone()
    return {**session, "user": _user_dict(user), "legal": legal}


@router.get("/wechat/config")
def wechat_config():
    """返回三种微信登录形态的可用状态，仅暴露 appid，不泄露 secret。"""
    mini_appid, mini_secret = _wechat_credentials("mini")
    open_appid, open_secret = _wechat_credentials("open")
    mp_appid, mp_secret = _wechat_credentials("mp")
    return {
        "mini_program": {
            "enabled": bool(mini_appid and mini_secret),
            "appid": mini_appid,
        },
        "open_platform": {
            "enabled": bool(open_appid and open_secret),
            "appid": open_appid,
        },
        "mp": {
            "enabled": bool(mp_appid and mp_secret),
            "appid": mp_appid,
        },
    }


@router.get("/wechat/open/url")
def wechat_open_url(redirect: str = ""):
    """开放平台「网站应用」扫码登录：返回带一次性 state 的授权地址。"""
    appid, secret = _wechat_credentials("open")
    if not appid or not secret:
        return error_response(
            "WECHAT_NOT_CONFIGURED", "未配置微信开放平台网站应用，暂不支持扫码登录", 501
        )
    with db_session() as conn:
        state = _create_state(conn, "open", redirect)
    query = urllib.parse.urlencode(
        {
            "appid": appid,
            "redirect_uri": _wechat_callback_url("open"),
            "response_type": "code",
            "scope": "snsapi_login",
            "state": state,
        }
    )
    auth_url = (
        f"https://open.weixin.qq.com/connect/qrconnect?{query}#wechat_redirect"
    )
    return {
        "auth_url": auth_url,
        "state": state,
        "expires_in": WECHAT_STATE_TTL_SECONDS,
    }


@router.get("/wechat/open/callback")
def wechat_open_callback(request: Request, code: str = "", state: str = ""):
    return _handle_wechat_callback("open", code, state, request)


@router.get("/wechat/mp/authorize")
def wechat_mp_authorize(redirect: str = ""):
    """公众号网页授权：直接 302 到微信授权页。"""
    appid, secret = _wechat_credentials("mp")
    if not appid or not secret:
        return error_response(
            "WECHAT_NOT_CONFIGURED", "未配置公众号网页授权，暂不支持微信内登录", 501
        )
    with db_session() as conn:
        state = _create_state(conn, "mp", redirect)
    query = urllib.parse.urlencode(
        {
            "appid": appid,
            "redirect_uri": _wechat_callback_url("mp"),
            "response_type": "code",
            "scope": "snsapi_userinfo",
            "state": state,
        }
    )
    auth_url = (
        f"https://open.weixin.qq.com/connect/oauth2/authorize?{query}#wechat_redirect"
    )
    return RedirectResponse(auth_url, status_code=302)


@router.get("/wechat/mp/callback")
def wechat_mp_callback(request: Request, code: str = "", state: str = ""):
    return _handle_wechat_callback("mp", code, state, request)


@router.post("/wechat/exchange")
def wechat_exchange(payload: WechatTicketRequest, request: Request, response: Response):
    """用回调下发的一次性 ticket 换取登录会话，ticket 60 秒内有效。"""
    invalid = error_response(
        "WECHAT_TICKET_INVALID", "微信登录凭证无效或已过期，请重新登录", 401
    )
    ticket = (payload.ticket or "").strip()
    if not ticket:
        return invalid
    cookie_digest = request.cookies.get(WECHAT_TICKET_COOKIE) or ""
    expected_digest = hashlib.sha256(ticket.encode("utf-8")).hexdigest()
    if not cookie_digest or not secrets.compare_digest(cookie_digest, expected_digest):
        return invalid
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM oauth_tickets WHERE ticket = ? AND used = 0", (ticket,)
        ).fetchone()
        if row is None:
            return invalid
        created_at = _parse_ts(row["created_at"])
        if (
            created_at is None
            or (datetime.now() - created_at).total_seconds()
            > WECHAT_TICKET_TTL_SECONDS
        ):
            return invalid
        user = conn.execute(
            "SELECT * FROM users WHERE id = ?", (row["user_id"],)
        ).fetchone()
        if user is None:
            return invalid
        status_error = _status_error(conn, user)
        if status_error is not None:
            return status_error
        consumed = conn.execute(
            "UPDATE oauth_tickets SET used = 1 WHERE id = ? AND used = 0", (row["id"],)
        )
        if not consumed.rowcount:
            return invalid
        session = _session_payload(conn, user["id"], request)
    response.delete_cookie(WECHAT_TICKET_COOKIE, path="/api/auth/wechat")
    return {**session, "user": _user_dict(user)}


@router.get("/sessions")
def list_sessions(request: Request, user: dict = Depends(current_user)):
    token = _bearer_token(request)
    current_hash = hash_token(token)
    now = datetime.now()
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM sessions WHERE user_id = ? AND revoked = 0 "
            "ORDER BY last_seen_at DESC, id DESC",
            (user["id"],),
        ).fetchall()
    items = []
    for row in rows:
        try:
            if datetime.fromisoformat(row["expires_at"]) <= now:
                continue
        except (TypeError, ValueError):
            continue
        items.append(
            {
                "id": row["id"],
                "device_label": row["device_label"] or "未知设备",
                "created_at": row["created_at"],
                "last_seen_at": row["last_seen_at"],
                "expires_at": row["expires_at"],
                "current": row["token"] == current_hash,
            }
        )
    return {"items": items}


@router.delete("/sessions/{session_id}")
def delete_session(session_id: int, user: dict = Depends(current_user)):
    with db_session() as conn:
        row = conn.execute(
            "SELECT id FROM sessions WHERE id = ? AND user_id = ?",
            (session_id, user["id"]),
        ).fetchone()
        if row is None:
            return error_response("NOT_FOUND", "登录设备不存在", 404)
        conn.execute("UPDATE sessions SET revoked = 1 WHERE id = ?", (session_id,))
    return Response(status_code=204)


@router.delete("/account")
def delete_account(
    payload: AccountDeleteRequest | None = None,
    user: dict = Depends(current_user),
):
    """申请注销：进入 7 天冷静期并撤销全部会话，期间可登录后撤销。"""
    if not payload or not payload.confirm:
        return error_response("CONFIRM_REQUIRED", "请先确认注销账号", 422)
    delete_at = (datetime.now() + timedelta(days=7)).isoformat(timespec="seconds")
    with db_session() as conn:
        conn.execute(
            "UPDATE users SET status = 'pending_delete', delete_at = ? WHERE id = ?",
            (delete_at, user["id"]),
        )
        conn.execute(
            "UPDATE sessions SET revoked = 1 WHERE user_id = ?", (user["id"],)
        )
    write_audit(user["id"], "account_delete_request", "user", user["id"], {
        "delete_at": delete_at,
    })
    return {"status": "pending_delete", "delete_at": delete_at}


@router.post("/account/cancel-delete")
def cancel_delete_account(user: dict = Depends(current_user)):
    """撤销注销申请：冷静期内登录后可恢复为 active。"""
    with db_session() as conn:
        conn.execute(
            "UPDATE users SET status = 'active', delete_at = NULL WHERE id = ?",
            (user["id"],),
        )
    write_audit(user["id"], "account_delete_cancel", "user", user["id"], {})
    return {"status": "active", "delete_at": None}


# ---------------- 个人数据导出（/api/me） ----------------

me_router = APIRouter(prefix="/api/me", tags=["me"])


@me_router.get("/export")
def export_my_data(user: dict = Depends(current_user)):
    """导出本人全部数据：账号、简历、初筛、面试、报告、训练计划、反馈与授权记录。"""
    with db_session() as conn:
        resumes = [
            dict(row)
            for row in conn.execute(
                "SELECT * FROM resumes WHERE user_id = ? ORDER BY id", (user["id"],)
            ).fetchall()
        ]
        screenings = [
            dict(row)
            for row in conn.execute(
                "SELECT * FROM screenings WHERE user_id = ? ORDER BY id",
                (user["id"],),
            ).fetchall()
        ]
        interviews = [
            dict(row)
            for row in conn.execute(
                "SELECT * FROM interviews WHERE user_id = ? ORDER BY id",
                (user["id"],),
            ).fetchall()
        ]
        reports = [
            dict(row)
            for row in conn.execute(
                "SELECT reports.* FROM reports "
                "JOIN interviews ON reports.interview_id = interviews.id "
                "WHERE interviews.user_id = ? ORDER BY reports.id",
                (user["id"],),
            ).fetchall()
        ]
        training_plans = [
            dict(row)
            for row in conn.execute(
                "SELECT * FROM training_plans WHERE user_id = ? ORDER BY id",
                (user["id"],),
            ).fetchall()
        ]
        feedback = [
            dict(row)
            for row in conn.execute(
                "SELECT * FROM feedback WHERE user_id = ? ORDER BY id", (user["id"],)
            ).fetchall()
        ]
        consents = [
            dict(row)
            for row in conn.execute(
                "SELECT * FROM user_consents WHERE user_id = ? ORDER BY id",
                (user["id"],),
            ).fetchall()
        ]
    return {
        "user": _user_dict(user),
        "resumes": resumes,
        "screenings": screenings,
        "interviews": interviews,
        "reports": reports,
        "training_plans": training_plans,
        "feedback": feedback,
        "consents": consents,
        "exported_at": _now(),
    }
