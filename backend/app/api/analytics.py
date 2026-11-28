"""埋点上报：前端与后端统一通过 8 个白名单事件写入 analytics_events。"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ..models import error_response
from ..services import analytics
from .auth import current_user

router = APIRouter(prefix="/api/analytics", tags=["analytics"])


class EventRequest(BaseModel):
    name: str
    props: dict | None = None
    interview_id: int | None = Field(default=None)


@router.post("/event")
def report_event(payload: EventRequest, user: dict = Depends(current_user)):
    """记录核心事件；名称不在白名单时返回 422。"""
    if payload.name not in analytics.EVENT_NAMES:
        return error_response(
            "INVALID_EVENT_NAME", "事件名称不在允许的白名单内", 422
        )
    analytics.record_event(
        user["id"],
        payload.name,
        payload.props or {},
        interview_id=payload.interview_id,
    )
    return {"ok": True, "name": payload.name}
