"""错题本：低分题沉淀、复练入口与掌握状态。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from ..db import db_session
from ..models import error_response
from ..services import wrong_book
from .auth import current_user

router = APIRouter(prefix="/api/wrong-questions", tags=["wrong-questions"])


class WrongQuestionUpdate(BaseModel):
    status: str


@router.get("")
def list_wrong_questions(
    status: str = Query("open"),
    q: str = Query(""),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: dict = Depends(current_user),
):
    with db_session() as conn:
        data = wrong_book.list_items(
            conn,
            user["id"],
            status=status,
            query=q,
            page=page,
            page_size=page_size,
        )
    return data


@router.patch("/{item_id}")
def update_wrong_question(
    item_id: int,
    payload: WrongQuestionUpdate,
    user: dict = Depends(current_user),
):
    if payload.status not in wrong_book.VALID_STATUS:
        return error_response(
            "INVALID_ARGUMENT", "status 仅支持 open / mastered", 422
        )
    with db_session() as conn:
        item = wrong_book.set_status(conn, user["id"], item_id, payload.status)
    if item is None:
        return error_response("NOT_FOUND", "错题不存在", 404)
    return item
