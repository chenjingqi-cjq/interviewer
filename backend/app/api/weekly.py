"""本周训练报告：最近 7 天的练习量、分数变化、薄弱技能与训练完成度。"""

from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends

from ..db import db_session, loads
from .auth import current_user

router = APIRouter(prefix="/api/weekly-report", tags=["weekly-report"])

DIMENSION_LABELS = {
    "professional": "专业能力",
    "logic": "逻辑思维",
    "expression": "表达沟通",
    "job_match": "岗位匹配",
    "adaptability": "应变能力",
    "professionalism": "职业素养",
}


def _avg(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 1) if values else None


def _delta(current, previous):
    if current is None or previous is None:
        return None
    return round(current - previous, 1)


def _reports(conn, user_id: int, start: str, end: str):
    return conn.execute(
        "SELECT i.id AS interview_id, i.created_at AS interview_created_at, "
        "r.total_score, r.dimension_scores_json, r.extra_json, r.created_at AS report_created_at "
        "FROM interviews i JOIN reports r ON r.interview_id = i.id AND r.is_current = 1 "
        "WHERE i.user_id = ? AND r.status = 'ready' "
        "AND r.created_at >= ? AND r.created_at < ? ORDER BY r.created_at",
        (user_id, start, end),
    ).fetchall()


def _summary(rows) -> dict:
    scores = [float(row["total_score"] or 0) for row in rows]
    dimensions: dict[str, list[float]] = {key: [] for key in DIMENSION_LABELS}
    for row in rows:
        data = loads(row["dimension_scores_json"], {}) or {}
        for key in dimensions:
            if data.get(key) is not None:
                dimensions[key].append(float(data[key]))
    return {
        "interviews": len(rows),
        "avg_score": _avg(scores),
        "dimensions": {
            key: _avg(values) for key, values in dimensions.items()
        },
    }


@router.get("")
def weekly_report(user: dict = Depends(current_user)):
    now = datetime.now()
    start = (now - timedelta(days=7)).isoformat(timespec="seconds")
    end = now.isoformat(timespec="seconds")
    prev_start = (now - timedelta(days=14)).isoformat(timespec="seconds")

    with db_session() as conn:
        current_rows = _reports(conn, user["id"], start, end)
        previous_rows = _reports(conn, user["id"], prev_start, start)
        current = _summary(current_rows)
        previous = _summary(previous_rows)
        dimensions = [
            {
                "key": key,
                "label": label,
                "current": current["dimensions"].get(key),
                "previous": previous["dimensions"].get(key),
                "delta": _delta(current["dimensions"].get(key), previous["dimensions"].get(key)),
            }
            for key, label in DIMENSION_LABELS.items()
        ]
        weak = {}
        for row in current_rows:
            extra = loads(row["extra_json"], {}) or {}
            for item in extra.get("knowledge_points") or []:
                name = str(item.get("name") or "").strip()
                if not name:
                    continue
                score = int(item.get("score") or 0)
                bucket = weak.setdefault(name, {"name": name, "scores": [], "count": 0})
                bucket["scores"].append(score)
                bucket["count"] += 1
        weak_skills = sorted(
            (
                {
                    "name": item["name"],
                    "score": round(sum(item["scores"]) / len(item["scores"])),
                    "count": item["count"],
                }
                for item in weak.values()
            ),
            key=lambda item: (item["score"], -item["count"]),
        )[:5]

        training = conn.execute(
            "SELECT COUNT(*) AS total, "
            "SUM(CASE WHEN tp.status = 1 THEN 1 ELSE 0 END) AS done "
            "FROM training_plans tp JOIN interviews i ON i.id = tp.interview_id "
            "WHERE i.user_id = ? AND tp.created_at >= ? AND tp.created_at < ?",
            (user["id"], start, end),
        ).fetchone()
        open_wrong = conn.execute(
            "SELECT COUNT(*) AS n FROM wrong_questions WHERE user_id = ? AND status = 'open'",
            (user["id"],),
        ).fetchone()["n"]

    return {
        "range": {"start": start, "end": end, "days": 7},
        "current": current,
        "previous": previous,
        "score_delta": _delta(current["avg_score"], previous["avg_score"]),
        "dimensions": dimensions,
        "weak_skills": weak_skills,
        "training": {
            "total": int(training["total"] or 0),
            "done": int(training["done"] or 0),
        },
        "wrong_open": int(open_wrong or 0),
    }
