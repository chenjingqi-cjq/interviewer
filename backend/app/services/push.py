"""Web Push：VAPID 密钥、订阅发送与失败清理。

密钥优先读环境变量 VAPID_PRIVATE_KEY 指向的 PEM 文件；未配置时在 data/ 下
自动生成一份并复用，避免每次重启换 key 导致旧订阅全部失效。
"""

from __future__ import annotations

import base64
import ipaddress
import json
import logging
import os
import socket
from pathlib import Path
from urllib.parse import urlparse

from ..db import DATA_DIR

logger = logging.getLogger("app.push")

PRIVATE_KEY_FILE = Path(DATA_DIR) / "vapid_private.pem"
# 占位主题，不是真实联系方式；部署时请通过 VAPID_SUBJECT 配置实际主题。
DEFAULT_SUBJECT = "https://example.invalid/"

# 只允许主流浏览器推送服务的 HTTPS 端点，避免用户把订阅地址指向内网形成 SSRF。
_ALLOWED_PUSH_SUFFIXES = (
    "fcm.googleapis.com",
    "android.googleapis.com",
    "push.services.mozilla.com",
    "updates.push.services.mozilla.com",
    "notify.windows.com",
    "push.apple.com",
)


def _is_public_ip(value: str) -> bool:
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return False
    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    )


def is_allowed_endpoint(endpoint: str) -> bool:
    """校验订阅 endpoint：必须 https、域名在推送服务白名单内、解析结果不是内网地址。"""
    try:
        parsed = urlparse(endpoint or "")
    except ValueError:
        return False
    if parsed.scheme != "https" or not parsed.hostname:
        return False
    if parsed.username or parsed.password:
        return False
    host = parsed.hostname.lower().rstrip(".")
    if not any(
        host == suffix or host.endswith("." + suffix)
        for suffix in _ALLOWED_PUSH_SUFFIXES
    ):
        return False
    try:
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except OSError:
        return False
    if not infos:
        return False
    return all(_is_public_ip(info[4][0]) for info in infos)


def _private_key_path() -> str:
    return (os.getenv("VAPID_PRIVATE_KEY") or str(PRIVATE_KEY_FILE)).strip()


def _ensure_key() -> str:
    path = _private_key_path()
    if path == str(PRIVATE_KEY_FILE) and not PRIVATE_KEY_FILE.exists():
        try:
            from py_vapid import Vapid01

            vapid = Vapid01()
            vapid.generate_keys()
            PRIVATE_KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
            vapid.save_key(str(PRIVATE_KEY_FILE))
            logger.info("vapid_key_generated path=%s", path)
        except Exception:
            logger.exception("vapid_key_generate_failed")
            return ""
    return path if Path(path).exists() or os.getenv("VAPID_PRIVATE_KEY") else ""


def configured() -> bool:
    try:
        return bool(_ensure_key())
    except Exception:
        return False


def public_key() -> str:
    """返回浏览器 PushManager 需要的 base64url 未压缩公钥。"""
    path = _ensure_key()
    if not path:
        return ""
    try:
        from cryptography.hazmat.primitives import serialization
        from py_vapid import Vapid01

        vapid = Vapid01.from_file(path)
        raw = vapid.public_key.public_bytes(
            serialization.Encoding.X962,
            serialization.PublicFormat.UncompressedPoint,
        )
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")
    except Exception:
        logger.exception("vapid_public_key_failed")
        return ""


def send(subscription: dict, title: str, body: str, url: str = "/#/notifications") -> bool:
    """向单条订阅发送通知；失效订阅返回 False，由调用方清理。"""
    path = _ensure_key()
    if not path:
        return False
    try:
        from pywebpush import WebPushException, webpush
    except Exception:
        logger.warning("pywebpush_not_installed")
        return False
    payload = json.dumps(
        {"title": title, "body": body, "url": url},
        ensure_ascii=False,
    )
    if not is_allowed_endpoint(str(subscription.get("endpoint") or "")):
        logger.warning("web_push_endpoint_rejected")
        return False
    try:
        webpush(
            subscription_info={
                "endpoint": subscription["endpoint"],
                "keys": {
                    "p256dh": subscription["p256dh"],
                    "auth": subscription["auth"],
                },
            },
            data=payload,
            vapid_private_key=path,
            vapid_claims={"sub": (os.getenv("VAPID_SUBJECT") or DEFAULT_SUBJECT).strip()},
            timeout=10,
        )
        return True
    except WebPushException as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        logger.warning("web_push_failed status=%s", status)
        return False
    except Exception:
        logger.exception("web_push_failed")
        return False


def send_to_user(user_id: int, title: str, body: str, url: str = "/#/notifications") -> dict:
    """给某个用户的全部订阅推送；410/404 的失效订阅顺手删除。"""
    from ..db import db_session

    sent, failed = 0, 0
    with db_session() as conn:
        rows = conn.execute(
            "SELECT id, endpoint, p256dh, auth FROM push_subscriptions WHERE user_id = ?",
            (int(user_id),),
        ).fetchall()
        for row in rows:
            ok = send(
                {
                    "endpoint": row["endpoint"],
                    "p256dh": row["p256dh"],
                    "auth": row["auth"],
                },
                title,
                body,
                url,
            )
            if ok:
                sent += 1
                conn.execute(
                    "UPDATE push_subscriptions SET last_reminded_at = ? WHERE id = ?",
                    (_now(), row["id"]),
                )
            else:
                failed += 1
                conn.execute(
                    "DELETE FROM push_subscriptions WHERE id = ?", (row["id"],)
                )
    return {"sent": sent, "failed": failed, "total": len(rows)}


def _now() -> str:
    from datetime import datetime

    return datetime.now().isoformat(timespec="seconds")
