"""埋点上报：前端与后端统一通过白名单事件写入 analytics_events。

登录用户上报全部事件；匿名访客仅允许首页曝光与浅层入口事件，
按匿名 id 做内存限流，匿名标识写入 props_json，不改动表结构。
"""

from __future__ import annotations

import time

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from ..db import db_session
from ..models import error_response
from ..services import analytics
from .auth import optional_user

router = APIRouter(prefix="/api/analytics", tags=["analytics"])

# 匿名访客可上报的事件：只覆盖「曝光 + 入口点击」，不涉及作答与报告内容。
ANON_EVENT_NAMES = ("page_view", "home_view", "sample_report_view", "entry_click")
# 客户端上报的 props 白名单：服务端二次过滤，避免夹带 PII 或无关内容。
PROP_KEYS = ("page", "mode", "step", "index", "seconds", "source", "job", "logged_in")
JOB_ALLOWED_EXTRA = set(" -_·/（）()")
JOB_MAX_LENGTH = 64
ANON_MINUTE_LIMIT = 20
ANON_DAY_LIMIT = 60
_RATE_BUCKETS: dict[str, list[float]] = {}
_RATE_BUCKET_SOFT_CAP = 5000


class EventRequest(BaseModel):
    name: str
    props: dict | None = None
    interview_id: int | None = Field(default=None)
    anon_id: str | None = None


def _clean_anon_id(raw: str | None) -> str:
    """只接受字母数字与连字符的匿名标识，长度 8-64，否则视为无效。"""
    text = (raw or "").strip()
    if not 8 <= len(text) <= 64:
        return ""
    if not all(ch.isalnum() or ch in "-_" for ch in text):
        return ""
    return text


def _anon_key(anon_id: str, request: Request) -> str:
    # anon_id 由客户端自填，不能作为限流身份（换一个字符串就能绕过）。
    # 匿名配额只认服务端看到的来源地址。
    host = request.client.host if request.client else "unknown"
    return f"ip:{host}"


def _anon_rate_ok(key: str) -> bool:
    """滑动窗口限流：每匿名 id 每分钟 20 条、每天 60 条。"""
    now = time.time()
    day_start = now - 86400
    stamps = [stamp for stamp in _RATE_BUCKETS.get(key, []) if stamp >= day_start]
    if len(stamps) >= ANON_DAY_LIMIT:
        _RATE_BUCKETS[key] = stamps
        return False
    if sum(1 for stamp in stamps if stamp >= now - 60) >= ANON_MINUTE_LIMIT:
        _RATE_BUCKETS[key] = stamps
        return False
    stamps.append(now)
    _RATE_BUCKETS[key] = stamps
    if len(_RATE_BUCKETS) > _RATE_BUCKET_SOFT_CAP:
        for extra_key in list(_RATE_BUCKETS):
            if extra_key == key:
                continue
            bucket = _RATE_BUCKETS.get(extra_key) or []
            if not bucket or bucket[-1] < day_start:
                _RATE_BUCKETS.pop(extra_key, None)
    return True


def _clean_props(props: dict) -> dict:
    """按白名单保留 props，岗位名做长度与字符校验，非法值直接丢弃。"""
    clean: dict = {}
    for key in PROP_KEYS:
        if key not in props:
            continue
        value = props[key]
        if key == "job":
            text = str(value).strip()[:JOB_MAX_LENGTH]
            if not text or not all(ch.isalnum() or ch in JOB_ALLOWED_EXTRA for ch in text):
                continue
            value = text
        elif key == "logged_in":
            value = bool(value)
        elif isinstance(value, bool):
            value = value
        elif isinstance(value, (int, float)):
            if not (-1_000_000_000 <= value <= 1_000_000_000):
                continue
            value = value
        elif isinstance(value, str):
            value = value.strip()[:80]
        else:
            continue
        clean[key] = value
    return clean


@router.post("/event")
def report_event(
    payload: EventRequest,
    request: Request,
    user: dict | None = Depends(optional_user),
):
    """记录核心事件；名称不在白名单时返回 422，匿名访客仅放行浅层事件。"""
    if payload.name not in analytics.EVENT_NAMES:
        return error_response(
            "INVALID_EVENT_NAME", "事件名称不在允许的白名单内", 422
        )

    props = _clean_props(payload.props or {})

    # 登录用户也保留匿名 id，用于把登录前的事件与登录后的事件归并到同一人。
    anon_id = _clean_anon_id(payload.anon_id)
    if user is None:
        if payload.name not in ANON_EVENT_NAMES:
            return error_response(
                "LOGIN_REQUIRED", "该事件需要登录后上报", 401
            )
        if not _anon_rate_ok(_anon_key(anon_id, request)):
            return error_response(
                "RATE_LIMITED", "上报过于频繁，请稍后再试", 429
            )
        user_id = None
    else:
        user_id = user["id"]
    if anon_id:
        props["anon_id"] = anon_id

    # interview_id 必须属于当前用户，避免伪造他人面试的完成/查看事件污染统计。
    if payload.interview_id is not None:
        if user_id is None:
            return error_response("LOGIN_REQUIRED", "该事件需要登录后上报", 401)
        with db_session() as conn:
            owned = conn.execute(
                "SELECT 1 FROM interviews WHERE id = ? AND user_id = ?",
                (payload.interview_id, user_id),
            ).fetchone()
        if owned is None:
            return error_response("NOT_FOUND", "面试不存在或无权访问", 404)

    analytics.record_event(
        user_id,
        payload.name,
        props,
        interview_id=payload.interview_id,
    )
    return {"ok": True, "name": payload.name}
