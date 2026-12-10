"""本地账号鉴权：PBKDF2 密码哈希、令牌会话与手机验证码。

本模块只负责与鉴权相关的领域逻辑，所有函数均接收数据库连接，不直接依赖 db 模块，
避免与 db.ensure_default_account 形成循环导入。
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import re
import secrets
from datetime import datetime, timedelta

logger = logging.getLogger("app.services.auth")

PBKDF2_ITERATIONS = 200_000
SESSION_TTL_DAYS = 7
CODE_TTL_SECONDS = 300
CODE_INTERVAL_SECONDS = 60
CODE_DAILY_LIMIT = 10
# 验证码错误次数上限：达到后该码立即作废，必须重新获取。
CODE_MAX_ATTEMPTS = 5
# 密码登录失败阈值与锁定时长。
LOGIN_MAX_FAILURES = 5
LOGIN_LOCK_MINUTES = 15
PHONE_PATTERN = re.compile(r"^1[3-9]\d{9}$")


class AuthError(Exception):
    """鉴权领域错误：由 API 层转换为统一 error_response。"""

    def __init__(self, code: str, message: str, status_code: int = 422):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS, dklen=32
    )
    return f"pbkdf2${PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str | None) -> bool:
    if not stored:
        return False
    try:
        scheme, iterations, salt_hex, hash_hex = stored.split("$")
        if scheme != "pbkdf2":
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            bytes.fromhex(salt_hex),
            int(iterations),
            dklen=32,
        )
    except (TypeError, ValueError):
        return False
    return hmac.compare_digest(digest.hex(), hash_hex)


def login_lock_seconds(conn, user_id: int) -> int:
    """返回账号剩余锁定秒数；未锁定或已到期返回 0。"""
    row = conn.execute(
        "SELECT locked_until FROM users WHERE id = ?", (user_id,)
    ).fetchone()
    if row is None:
        return 0
    locked_until = _parse_ts(row[0])
    if locked_until is None:
        return 0
    remaining = int((locked_until - datetime.now()).total_seconds())
    return remaining if remaining > 0 else 0


def record_login_failure(conn, user_id: int) -> int:
    """累计一次密码错误；达到阈值则锁定账号并返回锁定秒数，否则返回 0。"""
    row = conn.execute(
        "SELECT failed_logins FROM users WHERE id = ?", (user_id,)
    ).fetchone()
    failed = (int(row[0] or 0) if row is not None else 0) + 1
    if failed >= LOGIN_MAX_FAILURES:
        locked_until = (
            datetime.now() + timedelta(minutes=LOGIN_LOCK_MINUTES)
        ).isoformat(timespec="seconds")
        conn.execute(
            "UPDATE users SET failed_logins = 0, locked_until = ? WHERE id = ?",
            (locked_until, user_id),
        )
        return LOGIN_LOCK_MINUTES * 60
    conn.execute(
        "UPDATE users SET failed_logins = ? WHERE id = ?", (failed, user_id)
    )
    return 0


def clear_login_failures(conn, user_id: int) -> None:
    """登录成功后清零失败计数并解除锁定。"""
    conn.execute(
        "UPDATE users SET failed_logins = 0, locked_until = NULL WHERE id = ?",
        (user_id,),
    )


def create_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """会话表只存令牌哈希：数据库或备份泄露不能直接拿来登录。"""
    return hashlib.sha256((token or "").encode("utf-8")).hexdigest()


def _parse_ts(value) -> datetime | None:
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def detect_device(user_agent: str | None) -> str:
    """从 UA 粗略识别浏览器与操作系统，生成「Chrome · Windows」式设备标识。"""
    ua = (user_agent or "").lower()
    if not ua:
        return "未知设备"
    if "miniprogram" in ua:
        browser = "小程序"
    elif "micromessenger" in ua:
        browser = "微信"
    elif "edg/" in ua:
        browser = "Edge"
    elif "chrome/" in ua or "crios/" in ua:
        browser = "Chrome"
    elif "firefox/" in ua:
        browser = "Firefox"
    elif "safari/" in ua:
        browser = "Safari"
    else:
        browser = "未知设备"

    if "iphone" in ua or "ipad" in ua or "crios/" in ua:
        platform = "iOS"
    elif "android" in ua:
        platform = "Android"
    elif "windows" in ua:
        platform = "Windows"
    elif "macintosh" in ua or "mac os x" in ua:
        platform = "macOS"
    elif "linux" in ua:
        platform = "Linux"
    else:
        platform = ""
    return f"{browser} · {platform}" if platform else browser


def create_session(
    conn,
    user_id: int,
    user_agent: str | None,
    device_label: str | None = None,
) -> dict:
    token = create_token()
    now = datetime.now()
    expires_at = (now + timedelta(days=SESSION_TTL_DAYS)).isoformat(timespec="seconds")
    label = (device_label or "").strip() or detect_device(user_agent)
    cursor = conn.execute(
        "INSERT INTO sessions (user_id, token, device_label, user_agent, created_at, "
        "last_seen_at, expires_at, revoked) VALUES (?, ?, ?, ?, ?, ?, ?, 0)",
        (
            user_id,
            hash_token(token),
            label,
            (user_agent or "")[:400],
            now.isoformat(timespec="seconds"),
            now.isoformat(timespec="seconds"),
            expires_at,
        ),
    )
    return {
        "session_id": int(cursor.lastrowid),
        "token": token,
        "expires_at": expires_at,
    }


def resolve_session(conn, token: str):
    """校验令牌并滑动续期，返回用户行；失效时返回 None。"""
    if not token:
        return None
    hashed = hash_token(token)
    row = conn.execute("SELECT * FROM sessions WHERE token = ?", (hashed,)).fetchone()
    if row is None:
        # 兼容升级前已签发的明文令牌：命中后立即迁移为哈希存储。
        row = conn.execute(
            "SELECT * FROM sessions WHERE token = ?", (token,)
        ).fetchone()
        if row is not None:
            conn.execute(
                "UPDATE sessions SET token = ? WHERE id = ?", (hashed, row["id"])
            )
    if row is None:
        return None
    if row["revoked"]:
        return None
    now = datetime.now()
    expires_at = _parse_ts(row["expires_at"])
    if expires_at is None or expires_at <= now:
        conn.execute("UPDATE sessions SET revoked = 1 WHERE id = ?", (row["id"],))
        return None
    user = conn.execute(
        "SELECT u.*, r.permissions_json AS role_permissions FROM users u "
        "LEFT JOIN roles r ON u.role_id = r.id WHERE u.id = ?",
        (row["user_id"],),
    ).fetchone()
    if user is None or user["status"] not in ("active", "pending_delete"):
        return None
    conn.execute(
        "UPDATE sessions SET last_seen_at = ?, expires_at = ? WHERE id = ?",
        (
            now.isoformat(timespec="seconds"),
            (now + timedelta(days=SESSION_TTL_DAYS)).isoformat(timespec="seconds"),
            row["id"],
        ),
    )
    return user


def issue_code(conn, phone: str, purpose: str = "login") -> dict:
    """生成验证码：60 秒限频、单号每日 10 次、6 分钟有效。"""
    phone = (phone or "").strip()
    if not PHONE_PATTERN.match(phone):
        raise AuthError("INVALID_ARGUMENT", "请输入正确的 11 位手机号", 422)
    now = datetime.now()
    last = conn.execute(
        "SELECT created_at FROM login_codes WHERE phone = ? ORDER BY id DESC LIMIT 1",
        (phone,),
    ).fetchone()
    if last is not None:
        created_at = _parse_ts(last["created_at"])
        if created_at is not None and (now - created_at).total_seconds() < CODE_INTERVAL_SECONDS:
            raise AuthError(
                "CODE_TOO_FREQUENT", "验证码发送过于频繁，请 60 秒后再试", 429
            )

    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat(
        timespec="seconds"
    )
    daily = conn.execute(
        "SELECT COUNT(*) FROM login_codes WHERE phone = ? AND created_at >= ?",
        (phone, day_start),
    ).fetchone()[0]
    if daily >= CODE_DAILY_LIMIT:
        raise AuthError(
            "CODE_DAILY_LIMIT", "该手机号今日获取验证码次数已达上限", 429
        )

    code = f"{secrets.randbelow(1_000_000):06d}"
    expires_at = (now + timedelta(seconds=CODE_TTL_SECONDS)).isoformat(timespec="seconds")
    conn.execute(
        "INSERT INTO login_codes (phone, code, purpose, created_at, expires_at, used) "
        "VALUES (?, ?, ?, ?, ?, 0)",
        (
            phone,
            code,
            purpose,
            now.isoformat(timespec="seconds"),
            expires_at,
        ),
    )
    if os.environ.get("DEBUG") == "1":
        logger.debug("sms_code_issued phone=%s purpose=%s code=%s", phone, purpose, code)
    else:
        masked = f"{phone[:3]}****{phone[-4:]}" if len(phone) >= 7 else "***"
        logger.info("sms_code_issued phone=%s purpose=%s", masked, purpose)
    return {
        "code": code,
        "expires_in": CODE_TTL_SECONDS,
        "retry_after": CODE_INTERVAL_SECONDS,
        "expires_at": expires_at,
    }


def verify_code(conn, phone: str, code: str, purpose: str = "login") -> None:
    """校验最近一条未使用验证码，成功后标记已使用；错误累计达上限即作废。"""
    phone = (phone or "").strip()
    code = (code or "").strip()
    row = conn.execute(
        "SELECT * FROM login_codes WHERE phone = ? AND purpose = ? AND used = 0 "
        "ORDER BY id DESC LIMIT 1",
        (phone, purpose),
    ).fetchone()
    if row is None:
        raise AuthError("CODE_INVALID", "验证码无效，请重新获取", 422)
    expires_at = _parse_ts(row["expires_at"])
    if expires_at is None or expires_at <= datetime.now():
        raise AuthError("CODE_INVALID", "验证码已过期，请重新获取", 422)
    if not hmac.compare_digest(str(row["code"]), code):
        attempts = int(row["attempts"] or 0) + 1
        if attempts >= CODE_MAX_ATTEMPTS:
            # 连续错误达上限：直接作废验证码，避免被穷举。
            conn.execute(
                "UPDATE login_codes SET attempts = ?, used = 1 WHERE id = ?",
                (attempts, row["id"]),
            )
            raise AuthError(
                "CODE_TOO_MANY_ATTEMPTS", "验证码错误次数过多，请重新获取", 429
            )
        conn.execute(
            "UPDATE login_codes SET attempts = ? WHERE id = ?",
            (attempts, row["id"]),
        )
        raise AuthError("CODE_INVALID", "验证码不正确", 422)
    conn.execute("UPDATE login_codes SET used = 1 WHERE id = ?", (row["id"],))
