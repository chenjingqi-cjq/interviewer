"""意见反馈：C 端提交，管理端处理（管理端接口在 admin 模块）。"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ..db import db_session
from ..models import error_response
from ..services import content_guard
from .auth import current_user

router = APIRouter(prefix="/api/feedback", tags=["feedback"])


class FeedbackRequest(BaseModel):
    category: str = Field(default="其他", max_length=30)
    content: str = Field(min_length=5, max_length=2000)
    contact: str | None = Field(default=None, max_length=100)


@router.post("", status_code=201)
def submit_feedback(
    payload: FeedbackRequest,
    user: dict = Depends(current_user),
):
    content = payload.content.strip()
    if len(content) < 5:
        return error_response("INVALID_ARGUMENT", "反馈内容至少 5 个字符", 422)
    checked = content_guard.check_text(content)
    if checked["blocked"]:
        return error_response(
            "CONTENT_BLOCKED", "反馈内容包含敏感词，请修改后重试", 422
        )
    content = checked["masked_text"]
    created_at = datetime.now().isoformat(timespec="seconds")
    with db_session() as conn:
        cursor = conn.execute(
            "INSERT INTO feedback (user_id, category, content, contact, status, "
            "admin_reply, created_at) VALUES (?, ?, ?, ?, 'pending', '', ?)",
            (
                user["id"],
                (payload.category or "").strip() or "其他",
                content,
                (payload.contact or "").strip(),
                created_at,
            ),
        )
        feedback_id = int(cursor.lastrowid)
    return {"id": feedback_id}
