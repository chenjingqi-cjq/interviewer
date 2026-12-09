"""消息中心：通知列表、已读标记与未读数，供其他模块写入通知。"""

from __future__ import annotations

import re
from datetime import date, datetime

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response

from ..db import db_session
from ..models import error_response
from ..services.training import DUE_CLAUSE
from .auth import current_user

router = APIRouter(prefix="/api/notifications", tags=["notifications"])

TRAINING_NOTIFICATION_TITLE = "今日训练任务待完成"


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def notify(
    user_id: int,
    type: str,
    title: str,
    body: str = "",
    link: str = "",
    conn=None,
) -> int:
    """写入一条通知；传入已有连接时复用同一事务，避免 SQLite 写锁冲突。"""
    created_at = _now()

    def _insert(connection) -> int:
        cursor = connection.execute(
            "INSERT INTO notifications (user_id, type, title, body, link, is_read, "
            "created_at) VALUES (?, ?, ?, ?, ?, 0, ?)",
            (user_id, type, title, body or "", link or "", created_at),
        )
        return int(cursor.lastrowid)

    if conn is not None:
        return _insert(conn)
    with db_session() as connection:
        return _insert(connection)


def _ensure_training_notification(conn, user_id: int) -> None:
    """今天存在待完成训练任务、且今天未发过同类通知时补一条。"""
    # 按到期日算「今日」：7 天计划刚生成时只有第 1 天到期，不该报 21 个任务。
    pending = conn.execute(
        f"SELECT COUNT(*) AS count FROM training_plans "
        f"WHERE user_id = ? AND status != 2 AND {DUE_CLAUSE}",
        (user_id,),
    ).fetchone()["count"]
    if not pending:
        return
    day_start = f"{date.today().isoformat()}T00:00:00"
    exists = conn.execute(
        "SELECT 1 FROM notifications WHERE user_id = ? AND type = 'training' "
        "AND created_at >= ? LIMIT 1",
        (user_id, day_start),
    ).fetchone()
    if exists:
        return
    notify(
        user_id,
        "training",
        TRAINING_NOTIFICATION_TITLE,
        f"今日有 {pending} 个训练任务待完成，坚持练习巩固薄弱知识点。",
        "#/home",
        conn=conn,
    )


def _item(row, language: str = "zh") -> dict:
    title = row["title"]
    body = row["body"]
    if str(language or "").startswith("en") or language == "bilingual":
        title, body = _english_notification(row["type"], title, body)
    return {
        "id": row["id"],
        "type": row["type"],
        "title": title,
        "body": body,
        "link": row["link"],
        "is_read": bool(row["is_read"]),
        "created_at": row["created_at"],
    }


# 通知内容在写入时是中文；英文界面读取时按类型做等价翻译，历史数据同样生效。
def _english_notification(kind: str, title: str, body: str) -> tuple[str, str]:
    if kind == "training":
        if title == "今日训练任务待完成":
            title = "Training tasks due today"
        elif title == "该回来练习了":
            title = "Time to practice again"
        match = re.match(r"^今日有 (\d+) 个训练任务待完成，坚持练习巩固薄弱知识点。$", body or "")
        if match:
            body = (
                f"You have {match.group(1)} training tasks due today. "
                "Keep practicing to reinforce weak areas."
            )
        match = re.match(r"^你已 (\d+) 天未练习，还有 (\d+) 个训练任务待完成。$", body or "")
        if match:
            body = (
                f"You haven't practiced for {match.group(1)} days, and "
                f"{match.group(2)} training tasks are still due."
            )
    elif kind == "report_ready":
        if title == "面试报告已生成":
            title = "Interview report ready"
        match = re.match(r"^「(.+)」的报告已生成，点击查看得分与改进建议。$", body or "")
        if match:
            body = (
                f'The report for "{match.group(1)}" is ready. '
                "Open it to see your score and suggestions."
            )
    return title, body


@router.get("")
def list_notifications(
    unread_only: bool = Query(False),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    lang: str = Query("zh"),
    user: dict = Depends(current_user),
):
    offset = (page - 1) * page_size
    with db_session() as conn:
        _ensure_training_notification(conn, user["id"])
        where = "user_id = ?" + (" AND is_read = 0" if unread_only else "")
        total = conn.execute(
            f"SELECT COUNT(*) AS count FROM notifications WHERE {where}",
            (user["id"],),
        ).fetchone()["count"]
        rows = conn.execute(
            f"SELECT * FROM notifications WHERE {where} "
            "ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
            (user["id"], page_size, offset),
        ).fetchall()
        unread_count = conn.execute(
            "SELECT COUNT(*) AS count FROM notifications "
            "WHERE user_id = ? AND is_read = 0",
            (user["id"],),
        ).fetchone()["count"]
    return {
        "items": [_item(row, lang) for row in rows],
        "total": total,
        "unread_count": unread_count,
    }


@router.get("/unread-count")
def unread_count(user: dict = Depends(current_user)):
    """轻量未读数：供铃铛角标轮询，避免拉取整页通知列表。"""
    with db_session() as conn:
        count = conn.execute(
            "SELECT COUNT(*) AS count FROM notifications "
            "WHERE user_id = ? AND is_read = 0",
            (user["id"],),
        ).fetchone()["count"]
    return {"unread_count": count}


@router.post("/read-all")
def read_all(user: dict = Depends(current_user)):
    with db_session() as conn:
        conn.execute(
            "UPDATE notifications SET is_read = 1 WHERE user_id = ? AND is_read = 0",
            (user["id"],),
        )
    return Response(status_code=204)


@router.post("/{notification_id}/read")
def mark_read(notification_id: int, user: dict = Depends(current_user)):
    with db_session() as conn:
        row = conn.execute(
            "SELECT id FROM notifications WHERE id = ? AND user_id = ?",
            (notification_id, user["id"]),
        ).fetchone()
        if row is None:
            return error_response("NOT_FOUND", "通知不存在", 404)
        conn.execute(
            "UPDATE notifications SET is_read = 1 WHERE id = ? AND user_id = ?",
            (notification_id, user["id"]),
        )
    return Response(status_code=204)
