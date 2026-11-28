"""AI 调用日志：统一落库 ai_call_logs，供管理端审计与成本分析。"""

from __future__ import annotations

from datetime import datetime

from ..db import db_session

SUMMARY_LIMIT = 200


def _truncate(text, limit: int = SUMMARY_LIMIT) -> str:
    value = str(text or "")
    return value[:limit]


def log_ai_call(
    scene: str,
    model: str = "",
    prompt_version: str = "",
    input_summary: str = "",
    output_summary: str = "",
    latency_ms: int | None = None,
    tokens: int | None = None,
    status: str = "success",
    interview_id: int | None = None,
) -> None:
    """写入一条 AI 调用日志；日志失败不阻断主流程。"""
    try:
        with db_session() as conn:
            conn.execute(
                "INSERT INTO ai_call_logs (scene, model, prompt_version, "
                "input_summary, output_summary, latency_ms, tokens, status, "
                "interview_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    scene or "unknown",
                    model or "",
                    prompt_version or "",
                    _truncate(input_summary),
                    _truncate(output_summary),
                    latency_ms,
                    tokens,
                    status or "success",
                    interview_id,
                    datetime.now().isoformat(timespec="seconds"),
                ),
            )
    except Exception:
        # 旁路日志能力，写失败不影响业务返回。
        return
