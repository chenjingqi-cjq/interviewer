"""错题本：报告生成后把低分题沉淀为可复练的薄弱项。"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime

from ..db import dumps, loads

OPEN = "open"
MASTERED = "mastered"
VALID_STATUS = {OPEN, MASTERED}
# 低于该分数的题进入错题本；与“待提升”口径保持一致。
WRONG_SCORE_THRESHOLD = 60

_PUNCT_RE = re.compile(r"[\s，。？！、；：「」『』“”\"'（）()\[\]{}<>《》\-—_/\\|·,.:;!?]")


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _hash(text: str, category: str) -> str:
    normalized = _PUNCT_RE.sub("", text or "")
    return hashlib.sha256(f"{category}|{normalized}".encode("utf-8")).hexdigest()


def upsert_from_questions(
    conn, user_id: int | None, interview_id: int, questions: list[dict]
) -> int:
    """把一次报告里的低分题写入错题本；同一场重复生成不重复累计。"""
    if not user_id:
        return 0
    changed = 0
    now = _now()
    for question in questions or []:
        if question.get("skipped"):
            continue
        score = question.get("answer_score")
        if score is None or int(score) >= WRONG_SCORE_THRESHOLD:
            continue
        text = str(question.get("text") or "").strip()
        if not text:
            continue
        category = str(question.get("category") or "")
        question_hash = _hash(text, category)
        tags = question.get("skill_tags") or []
        source_idx = int(question.get("idx") or 0) or None
        existing = conn.execute(
            "SELECT * FROM wrong_questions WHERE user_id = ? AND question_hash = ?",
            (user_id, question_hash),
        ).fetchone()
        if existing is None:
            conn.execute(
                "INSERT INTO wrong_questions (user_id, question_hash, question_text, "
                "category, skill_tags_json, source_interview_id, source_question_idx, "
                "wrong_count, last_score, status, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, 'open', ?, ?)",
                (
                    user_id,
                    question_hash,
                    text,
                    category,
                    dumps(tags),
                    interview_id,
                    source_idx,
                    int(score),
                    now,
                    now,
                ),
            )
            changed += 1
            continue

        same_interview = int(existing["source_interview_id"] or 0) == int(interview_id)
        wrong_count = int(existing["wrong_count"] or 1) + (0 if same_interview else 1)
        # 同一场重算只刷新分数；新的一场再次答错才累计次数并重新打开。
        status = existing["status"] if same_interview else OPEN
        conn.execute(
            "UPDATE wrong_questions SET question_text = ?, category = ?, "
            "skill_tags_json = ?, source_interview_id = ?, source_question_idx = ?, "
            "wrong_count = ?, last_score = ?, status = ?, updated_at = ? WHERE id = ?",
            (
                text,
                category,
                dumps(tags),
                interview_id,
                source_idx,
                wrong_count,
                int(score),
                status,
                now,
                int(existing["id"]),
            ),
        )
        changed += 1
    return changed


def _row_dict(row) -> dict:
    return {
        "id": int(row["id"]),
        "question_text": row["question_text"],
        "category": row["category"],
        "skill_tags": loads(row["skill_tags_json"], []) or [],
        "source_interview_id": row["source_interview_id"],
        "source_question_idx": row["source_question_idx"],
        "wrong_count": int(row["wrong_count"] or 1),
        "last_score": row["last_score"],
        "status": row["status"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def list_items(
    conn,
    user_id: int,
    status: str = OPEN,
    query: str = "",
    page: int = 1,
    page_size: int = 20,
) -> dict:
    page = max(1, int(page or 1))
    page_size = max(1, min(100, int(page_size or 20)))
    where = ["user_id = ?"]
    params: list = [user_id]
    if status in VALID_STATUS:
        where.append("status = ?")
        params.append(status)
    if query.strip():
        where.append("(question_text LIKE ? OR skill_tags_json LIKE ?)")
        like = f"%{query.strip()}%"
        params.extend([like, like])
    clause = " AND ".join(where)
    total = conn.execute(
        f"SELECT COUNT(*) AS n FROM wrong_questions WHERE {clause}", tuple(params)
    ).fetchone()["n"]
    rows = conn.execute(
        f"SELECT * FROM wrong_questions WHERE {clause} "
        "ORDER BY wrong_count DESC, updated_at DESC LIMIT ? OFFSET ?",
        tuple(params + [page_size, (page - 1) * page_size]),
    ).fetchall()
    stats = {
        "open": conn.execute(
            "SELECT COUNT(*) AS n FROM wrong_questions WHERE user_id = ? AND status = 'open'",
            (user_id,),
        ).fetchone()["n"],
        "mastered": conn.execute(
            "SELECT COUNT(*) AS n FROM wrong_questions WHERE user_id = ? AND status = 'mastered'",
            (user_id,),
        ).fetchone()["n"],
    }
    return {
        "items": [_row_dict(row) for row in rows],
        "total": int(total or 0),
        "page": page,
        "page_size": page_size,
        "stats": stats,
    }


def set_status(conn, user_id: int, item_id: int, status: str) -> dict | None:
    if status not in VALID_STATUS:
        return None
    row = conn.execute(
        "SELECT * FROM wrong_questions WHERE id = ? AND user_id = ?",
        (item_id, user_id),
    ).fetchone()
    if row is None:
        return None
    conn.execute(
        "UPDATE wrong_questions SET status = ?, updated_at = ? WHERE id = ?",
        (status, _now(), item_id),
    )
    updated = conn.execute(
        "SELECT * FROM wrong_questions WHERE id = ?", (item_id,)
    ).fetchone()
    return _row_dict(updated)
