"""题目级反馈：报告页对单题标记「不相关 / 评分偏高 / 评分偏低」。

写入 question_feedback 表（唯一键保证同一面试同题同类型幂等），后台按题聚合。
该表为新增表，首次使用时懒建，避免改动共享建表脚本引发并行冲突。
"""

from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from ..db import IntegrityError, db_session
from ..models import error_response
from .admin_content import require_permission_view
from .auth import current_user, require_admin

router = APIRouter(tags=["question-feedback"])

# 允许的反馈类型。
FEEDBACK_TYPES = ("irrelevant", "too_high", "too_low")

# 进程内标记：建表只需成功执行一次。
_TABLE_READY = False


def _ensure_table(conn) -> None:
    """幂等建表：question_feedback 记录单题反馈与聚合维度。

    表结构以「用户 + 面试 + 题号 + 类型」为唯一键，兼容已有数据库中的同名表。
    """
    global _TABLE_READY
    if _TABLE_READY:
        return
    conn.execute(
        "CREATE TABLE IF NOT EXISTS `question_feedback` ("
        "`id` BIGINT NOT NULL AUTO_INCREMENT,"
        "`user_id` BIGINT DEFAULT NULL,"
        "`interview_id` BIGINT NOT NULL,"
        "`question_idx` BIGINT NOT NULL,"
        "`type` VARCHAR(32) NOT NULL,"
        "`created_at` VARCHAR(32) NOT NULL,"
        "PRIMARY KEY (`id`),"
        "UNIQUE KEY `uk_qfb` (`user_id`, `interview_id`, `question_idx`, `type`),"
        "KEY `idx_qfb_type` (`type`, `created_at`)"
        ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci"
    )
    _TABLE_READY = True


class QuestionFeedbackRequest(BaseModel):
    type: str


@router.post("/api/interviews/{interview_id}/questions/{idx}/feedback")
def submit_question_feedback(
    interview_id: int,
    idx: int,
    payload: QuestionFeedbackRequest,
    user: dict = Depends(current_user),
):
    """提交单题反馈：校验归属与题号，重复提交按唯一键幂等返回成功。"""
    feedback_type = (payload.type or "").strip()
    if feedback_type not in FEEDBACK_TYPES:
        return error_response(
            "INVALID_ARGUMENT",
            "反馈类型仅支持 irrelevant / too_high / too_low",
            422,
        )

    now = datetime.now().isoformat(timespec="seconds")
    with db_session() as conn:
        _ensure_table(conn)
        interview = conn.execute(
            "SELECT id FROM interviews WHERE id = ? AND user_id = ?",
            (interview_id, user["id"]),
        ).fetchone()
        if interview is None:
            return error_response("NOT_FOUND", "面试会话不存在", 404)
        question = conn.execute(
            "SELECT id FROM questions WHERE interview_id = ? AND idx = ?",
            (interview_id, idx),
        ).fetchone()
        if question is None:
            return error_response("NOT_FOUND", "题目不存在", 404)

        try:
            conn.execute(
                "INSERT INTO question_feedback (user_id, interview_id, "
                "question_idx, `type`, created_at) VALUES (?, ?, ?, ?, ?)",
                (
                    user["id"],
                    interview_id,
                    idx,
                    feedback_type,
                    now,
                ),
            )
        except IntegrityError:
            # 唯一键冲突说明已反馈过，保持幂等。
            return {"ok": True}
    return {"ok": True}


@router.get("/api/admin/question-feedback")
def admin_question_feedback(
    days: int = Query(30, ge=1, le=365),
    _admin: dict = Depends(require_permission_view("questions")),
    _admin_role: dict = Depends(require_admin),
):
    """按题目聚合区间内反馈：返回每题的三种标记计数，按反馈总量降序。"""
    cutoff = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
    with db_session() as conn:
        _ensure_table(conn)
        rows = conn.execute(
            "SELECT COALESCE(q.bank_id, q.id) AS question_id, "
            "MAX(q.text) AS fallback_text, "
            "MAX(qb.text) AS bank_text, "
            "SUM(CASE WHEN qf.`type` = ? THEN 1 ELSE 0 END) AS irrelevant, "
            "SUM(CASE WHEN qf.`type` = ? THEN 1 ELSE 0 END) AS too_high, "
            "SUM(CASE WHEN qf.`type` = ? THEN 1 ELSE 0 END) AS too_low, "
            "COUNT(*) AS total "
            "FROM question_feedback qf "
            "JOIN questions q ON q.interview_id = qf.interview_id "
            "AND q.idx = qf.question_idx "
            "LEFT JOIN question_bank_items qb ON qb.id = q.bank_id "
            "WHERE qf.created_at >= ? "
            "GROUP BY question_id "
            "ORDER BY total DESC, question_id ASC",
            (*FEEDBACK_TYPES, cutoff),
        ).fetchall()

    return [
        {
            "question_id": int(row["question_id"]),
            "text": (row["bank_text"] or row["fallback_text"] or ""),
            "irrelevant": int(row["irrelevant"] or 0),
            "too_high": int(row["too_high"] or 0),
            "too_low": int(row["too_low"] or 0),
        }
        for row in rows
    ]
