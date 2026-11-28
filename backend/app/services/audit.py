"""审计日志：敏感操作写入 audit_logs，供管理端查询。"""

from __future__ import annotations

from datetime import datetime

from ..db import db_session, dumps


def write_audit(
    user_id: int | None,
    action: str,
    target_type: str = "",
    target_id: int | None = None,
    detail: dict | None = None,
    conn=None,
) -> None:
    """写入一条审计日志；审计失败不阻断主业务流程。"""
    values = (
        user_id,
        action,
        target_type or "",
        target_id,
        dumps(detail or {}),
        datetime.now().isoformat(timespec="seconds"),
    )
    sql = (
        "INSERT INTO audit_logs (user_id, action, target_type, target_id, "
        "detail_json, created_at) VALUES (?, ?, ?, ?, ?, ?)"
    )
    try:
        if conn is not None:
            conn.execute(sql, values)
            return
        with db_session() as session:
            session.execute(sql, values)
    except Exception:
        # 审计为旁路能力，不能因日志写入失败影响业务返回。
        return
