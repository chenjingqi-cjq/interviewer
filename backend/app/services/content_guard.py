"""敏感词检查：命中拦截词返回 blocked，命中脱敏词替换为 ***。"""

from __future__ import annotations

from datetime import datetime

from ..db import db_session, dumps


def check_text(text: str | None) -> dict:
    """检查文本敏感词，返回 {blocked, masked_text, hits}。"""
    source = text or ""
    with db_session() as conn:
        rows = conn.execute(
            "SELECT word, action FROM sensitive_words ORDER BY LENGTH(word) DESC"
        ).fetchall()

    masked = source
    hits: list[dict] = []
    blocked = False
    for row in rows:
        word = (row["word"] or "").strip()
        if not word or word not in masked:
            continue
        action = row["action"] if row["action"] in ("block", "mask") else "block"
        hits.append({"word": word, "action": action})
        if action == "block":
            blocked = True
        else:
            masked = masked.replace(word, "***")
    return {"blocked": blocked, "masked_text": masked, "hits": hits}


def _active_words(conn) -> list[str]:
    return [
        str(row[0])
        for row in conn.execute("SELECT word FROM sensitive_words").fetchall()
        if row[0]
    ]


def _insert_report_item(conn, report_id: int, interview_id: int, text: str, hits: list[str]) -> None:
    conn.execute(
        "INSERT IGNORE INTO moderation_items "
        "(kind, item_id, ref_id, title, excerpt, hit_words, status, created_at) "
        "VALUES ('report', ?, ?, ?, ?, ?, 'pending', ?)",
        (
            report_id,
            interview_id,
            f"报告 #{report_id}（面试 #{interview_id}）",
            text[:120],
            dumps(hits),
            datetime.now().isoformat(timespec="seconds"),
        ),
    )


def enqueue_report_moderation(conn, report_id: int, interview_id: int, text: str) -> bool:
    """报告命中敏感词时写入待审队列；同一报告只入队一次。"""
    hits = [word for word in _active_words(conn) if word in (text or "")]
    if not hits:
        return False
    _insert_report_item(conn, report_id, interview_id, text or "", hits)
    return True


def backfill_moderation_queue() -> int:
    """升级后首次启动时，把历史 current 报告的敏感词命中补入队列。"""
    with db_session() as conn:
        marker = conn.execute(
            "SELECT 1 FROM sys_dicts WHERE dict_type = 'moderation' "
            "AND dict_key = 'backfilled' LIMIT 1"
        ).fetchone()
        if marker is not None:
            return 0
        words = _active_words(conn)
        count = 0
        if words:
            rows = conn.execute(
                "SELECT id, interview_id, suggestions_json, extra_json "
                "FROM reports WHERE is_current = 1"
            ).fetchall()
            for row in rows:
                text = f"{row['suggestions_json'] or ''} {row['extra_json'] or ''}"
                hits = [word for word in words if word in text]
                if not hits:
                    continue
                _insert_report_item(conn, row["id"], row["interview_id"], text, hits)
                count += 1
        conn.execute(
            "INSERT IGNORE INTO sys_dicts "
            "(dict_type, dict_key, label, value, sort, status, created_at) "
            "VALUES ('moderation', 'backfilled', '历史报告审核回填', ?, 0, 'active', ?)",
            (
                str(count),
                datetime.now().isoformat(timespec="seconds"),
            ),
        )
    return count
