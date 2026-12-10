"""报告分享只读访问：按 token 返回脱敏报告，不含简历原文、环境事件与作答原文。"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter

from ..db import db_session, loads
from ..models import error_response
from ..services.interviewer import DIMENSIONS
from .interviews import (
    CATEGORY_LABELS,
    MODE_PRESETS,
    LEGACY_MODES,
    _answered_count,
    _language_of,
    _parse_ts,
    _report_question_items,
    _training_plan_groups,
)

router = APIRouter(prefix="/api/share", tags=["share"])


@router.get("/{token}")
def get_shared_report(token: str):
    with db_session() as conn:
        share = conn.execute(
            "SELECT * FROM shares WHERE token = ?", (token,)
        ).fetchone()
        if not share or share["revoked"]:
            return error_response("NOT_FOUND", "分享链接不存在或已撤销", 404)
        expires_at = _parse_ts(share["expires_at"])
        if expires_at is None or expires_at <= datetime.now():
            return error_response("SHARE_EXPIRED", "分享链接已过期", 410)

        interview = conn.execute(
            "SELECT * FROM interviews WHERE id = ?", (share["interview_id"],)
        ).fetchone()
        if not interview:
            return error_response("NOT_FOUND", "分享内容不存在", 404)
        report = conn.execute(
            "SELECT * FROM reports WHERE interview_id = ? AND is_current = 1 "
            "ORDER BY id DESC LIMIT 1",
            (interview["id"],),
        ).fetchone()
        report_status = report["status"] if report and "status" in report.keys() else "ready"
        if not report or report_status != "ready":
            return error_response("NOT_FOUND", "报告尚未生成完成", 404)
        question_rows = conn.execute(
            "SELECT * FROM questions WHERE interview_id = ? ORDER BY idx",
            (interview["id"],),
        ).fetchall()
        training_rows = conn.execute(
            "SELECT DISTINCT knowledge_point FROM training_plans WHERE interview_id = ? "
            "ORDER BY knowledge_point",
            (interview["id"],),
        ).fetchall()
        training_plan = _training_plan_groups(conn, interview["id"])

    extra = loads(report["extra_json"], {}) if "extra_json" in report.keys() else {}
    language = _language_of(interview)
    knowledge_points = [
        {
            "name": point.get("name"),
            "score": point.get("score"),
            "level": point.get("level"),
        }
        for point in ((extra or {}).get("knowledge_points") or [])
        if isinstance(point, dict)
    ]
    mode = interview["mode"]
    return {
        "interview": {
            "id": interview["id"],
            "job_title": interview["job_title"],
            "mode": mode,
            "mode_label": MODE_PRESETS.get(mode, {}).get("label")
            or LEGACY_MODES.get(mode, mode),
            "status": interview["status"],
            "question_total": interview["question_total"],
            "answered_count": _answered_count(question_rows),
            "created_at": interview["created_at"],
            "finished_at": interview["finished_at"],
        },
        "report": {
            "total_score": report["total_score"],
            "hire_verdict": report["hire_verdict"],
            "dimension_scores": loads(report["dimension_scores_json"], {}) or {},
            "dimension_labels": (extra or {}).get("dimension_labels")
            or {key: name for key, name in DIMENSIONS},
            "strengths": loads(report["strengths_json"], []) or [],
            "weaknesses": loads(report["weaknesses_json"], []) or [],
            "suggestions": loads(report["suggestions_json"], []) or [],
            "knowledge_points": knowledge_points,
            "questions": _report_question_items(question_rows, language=language),
            "training_points": [
                row["knowledge_point"] for row in training_rows
            ],
            "training_plan": training_plan,
            "engine": report["engine"],
            "created_at": report["created_at"],
        },
        "expires_at": share["expires_at"],
    }
