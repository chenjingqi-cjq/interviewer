"""训练计划：待完成统计、今日任务与打卡完成。"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends

from ..db import db_session
from ..models import error_response
from ..services import analytics
from ..services.training import DUE_CLAUSE
from .auth import current_user

router = APIRouter(prefix="/api/training", tags=["training"])


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _task_dict(row) -> dict:
    return {
        "id": row["id"],
        "interview_id": row["interview_id"],
        "knowledge_point": row["knowledge_point"],
        "day_index": row["day_index"],
        "task_text": row["task_text"],
        "status": row["status"],
        "done_at": row["done_at"],
    }


@router.get("")
def get_training_plan(user: dict = Depends(current_user)):
    """训练计划总览：待完成数、完成率、今日任务与按知识点分组的全量任务。"""
    with db_session() as conn:
        rows = conn.execute(
            f"SELECT *, {DUE_CLAUSE} AS is_due FROM training_plans "
            "WHERE user_id = ? ORDER BY id",
            (user["id"],),
        ).fetchall()
        total = len(rows)
        done = sum(1 for row in rows if row["status"] == 2)
        groups: dict[str, list[dict]] = {}
        today: list[dict] = []
        seen_pending: set[str] = set()
        for row in rows:
            task = _task_dict(row)
            task["is_due"] = bool(row["is_due"])
            groups.setdefault(row["knowledge_point"], []).append(task)
            # 每个知识点只推最早那条已到期、未完成的：打完卡要等明天才冒出下一天。
            if (
                row["status"] != 2
                and row["is_due"]
                and row["knowledge_point"] not in seen_pending
            ):
                seen_pending.add(row["knowledge_point"])
                today.append(task)
    return {
        "pending": total - done,
        "total": total,
        "completion_rate": round(done / total * 100) if total else 0,
        "today": today,
        "items": [
            {"knowledge_point": name, "days": tasks}
            for name, tasks in groups.items()
        ],
    }


@router.post("/{plan_id}/done")
def complete_training_task(plan_id: int, user: dict = Depends(current_user)):
    """打卡完成任务：重复调用幂等返回相同结果。"""
    changed = False
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM training_plans WHERE id = ? AND user_id = ?",
            (plan_id, user["id"]),
        ).fetchone()
        if not row:
            return error_response("NOT_FOUND", "训练任务不存在", 404)
        if row["status"] != 2:
            conn.execute(
                "UPDATE training_plans SET status = 2, done_at = ? "
                "WHERE id = ? AND user_id = ?",
                (_now(), plan_id, user["id"]),
            )
            changed = True
            row = conn.execute(
                "SELECT * FROM training_plans WHERE id = ? AND user_id = ?",
                (plan_id, user["id"]),
            ).fetchone()
    if changed:
        analytics.record_event(
            user["id"],
            "training_done",
            {"knowledge_point": row["knowledge_point"]},
            interview_id=row["interview_id"],
        )
    return _task_dict(row)
