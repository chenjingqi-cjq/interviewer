"""Web Push 订阅管理：配置、订阅、退订、测试推送。"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from ..db import db_session
from ..models import error_response
from ..services import push as push_service
from .auth import current_user

router = APIRouter(prefix="/api/push", tags=["push"])


class SubscriptionKeys(BaseModel):
    p256dh: str = ""
    auth: str = ""


class SubscriptionRequest(BaseModel):
    endpoint: str = ""
    keys: SubscriptionKeys | None = None


class UnsubscribeRequest(BaseModel):
    endpoint: str = ""


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


@router.get("/config")
def push_config():
    """公开配置：前端用 public_key 发起 PushManager 订阅。"""
    return {
        "configured": push_service.configured(),
        "public_key": push_service.public_key() if push_service.configured() else "",
        "subject": "teae",
    }


@router.get("/status")
def push_status(user: dict = Depends(current_user)):
    with db_session() as conn:
        count = conn.execute(
            "SELECT COUNT(*) FROM push_subscriptions WHERE user_id = ?",
            (user["id"],),
        ).fetchone()[0]
    return {"subscribed": int(count) > 0, "count": int(count)}


@router.post("/subscribe")
def subscribe(payload: SubscriptionRequest, user: dict = Depends(current_user)):
    endpoint = (payload.endpoint or "").strip()
    keys = payload.keys
    if not endpoint or not keys or not keys.p256dh or not keys.auth:
        return error_response("INVALID_ARGUMENT", "订阅信息不完整", 422)
    if not push_service.is_allowed_endpoint(endpoint):
        return error_response("INVALID_ENDPOINT", "订阅地址不受支持", 422)
    now = _now()
    with db_session() as conn:
        # endpoint 全局唯一：已绑定其他账号时拒绝，避免仅凭 endpoint 接管订阅。
        existing = conn.execute(
            "SELECT user_id FROM push_subscriptions WHERE endpoint = ?",
            (endpoint[:512],),
        ).fetchone()
        if existing is not None and int(existing["user_id"]) != int(user["id"]):
            return error_response("ENDPOINT_CONFLICT", "该订阅已绑定其他账号", 409)
        conn.execute(
            "INSERT INTO push_subscriptions "
            "(user_id, endpoint, p256dh, auth, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?) "
            "ON DUPLICATE KEY UPDATE "
            "p256dh = VALUES(p256dh), auth = VALUES(auth), updated_at = VALUES(updated_at)",
            (user["id"], endpoint[:512], keys.p256dh[:255], keys.auth[:255], now, now),
        )
    return {"ok": True}


@router.post("/unsubscribe")
def unsubscribe(payload: UnsubscribeRequest, user: dict = Depends(current_user)):
    endpoint = (payload.endpoint or "").strip()
    if not endpoint:
        return error_response("INVALID_ARGUMENT", "缺少订阅地址", 422)
    with db_session() as conn:
        conn.execute(
            "DELETE FROM push_subscriptions WHERE user_id = ? AND endpoint = ?",
            (user["id"], endpoint[:512]),
        )
    return {"ok": True}


@router.post("/test")
def test_push(user: dict = Depends(current_user)):
    if not push_service.configured():
        return error_response("PUSH_DISABLED", "服务端未启用 Web Push", 503)
    result = push_service.send_to_user(
        user["id"],
        "面试排练提醒",
        "桌面提醒已开启。训练任务到期时，会在这里提醒你。",
        "/#/notifications",
    )
    if not result["total"]:
        return error_response("NO_SUBSCRIPTION", "还没有订阅，请先开启桌面提醒", 409)
    return result
