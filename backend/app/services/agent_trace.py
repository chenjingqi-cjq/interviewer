"""智能体决策轨迹：把面试链路中的角色分工、工具调用与引擎来源落库。

轨迹只做记录与展示，不参与评分或出题逻辑；写入失败不应影响主流程。
"""

from __future__ import annotations

import re
from datetime import datetime


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _clip(value, limit: int = 255) -> str:
    text = str(value or "").strip()
    return text[:limit]


def add(
    conn,
    interview_id: int,
    role: str,
    stage: str,
    summary: str,
    *,
    question_idx: int = 0,
    engine: str = "",
    model: str = "",
    tool_name: str = "",
    tool_query: str = "",
    hits: int | None = None,
    fallback_reason: str = "",
    latency_ms: int | None = None,
) -> None:
    """写入一条轨迹。调用方负责事务；这里吞掉异常，避免影响面试主链路。"""
    try:
        conn.execute(
            "INSERT INTO interview_agent_traces (interview_id, question_idx, role, stage, "
            "engine, model, tool_name, tool_query, hits, summary, fallback_reason, "
            "latency_ms, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                int(interview_id),
                int(question_idx or 0),
                _clip(role, 64),
                _clip(stage, 64),
                _clip(engine, 32),
                _clip(model, 128),
                _clip(tool_name, 64),
                str(tool_query or "")[:2000],
                int(hits) if hits is not None else None,
                str(summary or "")[:2000],
                _clip(fallback_reason),
                int(latency_ms) if latency_ms is not None else None,
                _now(),
            ),
        )
    except Exception:  # noqa: BLE001 - 轨迹失败不影响面试
        return


def list_for_interview(conn, interview_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM interview_agent_traces WHERE interview_id = ? ORDER BY id",
        (int(interview_id),),
    ).fetchall()
    items = []
    for row in rows:
        keys = row.keys()
        items.append(
            {
                "id": row["id"],
                "question_idx": row["question_idx"] or 0,
                "role": row["role"],
                "stage": row["stage"],
                "engine": row["engine"] or "",
                "model": row["model"] or "",
                "tool_name": row["tool_name"] or "",
                "tool_query": row["tool_query"] or "",
                "hits": row["hits"],
                "summary": row["summary"] or "",
                "fallback_reason": (
                    row["fallback_reason"] if "fallback_reason" in keys else ""
                )
                or "",
                "latency_ms": row["latency_ms"],
                "created_at": row["created_at"],
            }
        )
    return items


def engine_meta(engine: str) -> tuple[str, str]:
    """返回 (engine, model) 展示口径：模型引擎用真实模型名，规则引擎标规则。"""
    if (engine or "").lower() in ("llm", "local-ft", "local_ft"):
        from . import llm

        return engine or "llm", llm.model_name()
    if (engine or "").lower() in ("mock", "test"):
        return "mock", "模拟引擎"
    return engine or "fallback", "规则引擎"


def _latest_report(conn, user_id: int | None):
    """最近一场已生成报告及其知识点，供跨场次记忆复用。"""
    if not user_id:
        return None
    try:
        row = conn.execute(
            "SELECT r.extra_json, r.total_score, r.created_at AS report_created_at, "
            "i.id AS interview_id, i.job_title, i.created_at AS interview_created_at "
            "FROM reports r JOIN interviews i ON i.id = r.interview_id "
            "WHERE i.user_id = ? AND i.status IN ('finished', 'expired') "
            "AND r.is_current = 1 ORDER BY r.created_at DESC, r.id DESC LIMIT 1",
            (int(user_id),),
        ).fetchone()
    except Exception:  # noqa: BLE001
        return None
    if not row:
        return None
    from ..db import loads

    extra = loads(row["extra_json"], {}) or {}
    points = [
        item
        for item in (extra.get("knowledge_points") or [])
        if str(item.get("name") or "").strip()
    ]
    if not points:
        return None
    weakest = min(
        points,
        key=lambda item: (
            int(item.get("score") or 0),
            -int(item.get("count") or 0),
            str(item.get("name") or ""),
        ),
    )
    return row, {
        "name": str(weakest.get("name")).strip(),
        "score": weakest.get("score"),
        "count": weakest.get("count"),
    }


def last_weak_point(conn, user_id: int | None) -> dict | None:
    """读取上一场报告里最薄弱的知识点（批次 2A 的记忆入口）。"""
    found = _latest_report(conn, user_id)
    return found[1] if found else None


def _clip_quote(text: str, limit: int = 96) -> str:
    """从作答原文里取一句可引用的原话，优先带数字的结果句。"""
    cleaned = re.sub(r"\s+", " ", text or "").strip()
    if not cleaned:
        return ""
    parts = [part.strip() for part in re.split(r"(?<=[。！？!?；;])", cleaned) if part.strip()]
    chosen = next(
        (part for part in parts if re.search(r"\d", part) and len(part) >= 10),
        parts[0] if parts else cleaned,
    )
    if len(chosen) > limit:
        chosen = chosen[:limit].rstrip("，,、；; ") + "…"
    return chosen


def _quote_for(conn, interview_id: int, name: str) -> str:
    """在该场作答里优先找命中薄弱知识点的题，退化为最低分题。"""
    try:
        rows = conn.execute(
            "SELECT answer_text, skill_tags, answer_score FROM questions "
            "WHERE interview_id = ? ORDER BY idx",
            (int(interview_id),),
        ).fetchall()
    except Exception:  # noqa: BLE001
        return ""
    from ..db import loads

    fallback = None
    for row in rows:
        text = str(row["answer_text"] or "").strip()
        if not text or text == "（超时未作答）":
            continue
        tags = [str(tag) for tag in (loads(row["skill_tags"], []) or [])]
        if name and name in tags:
            return _clip_quote(text)
        if fallback is None:
            fallback = text
    return _clip_quote(fallback or "")


def _gap_quote(conn, interview_id: int, gap: str) -> str:
    """按缺口类型找一条对应作答原话，用于错误模式记忆。"""
    if not gap:
        return ""
    try:
        rows = conn.execute(
            "SELECT answer_text, follow_up_answer FROM questions "
            "WHERE interview_id = ? AND (follow_up_gap = ? OR follow_up2_gap = ?) "
            "ORDER BY idx",
            (int(interview_id), gap, gap),
        ).fetchall()
    except Exception:  # noqa: BLE001
        return ""
    for row in rows:
        text = str(row["answer_text"] or "").strip()
        if text and text != "（超时未作答）":
            return _clip_quote(text)
        text = str(row["follow_up_answer"] or "").strip()
        if text and text != "（超时未作答）":
            return _clip_quote(text)
    return ""


MEMORY_DECAY_DAYS = 60
MEMORY_MIN_FACTOR = 0.6


def _decay_factor(updated_at: str) -> float:
    """按时间衰减记忆权重：60 天内线性衰减，最低保留 60%。"""
    try:
        days = max(0, (datetime.now() - datetime.fromisoformat(updated_at)).days)
    except (TypeError, ValueError):
        return MEMORY_MIN_FACTOR
    return max(MEMORY_MIN_FACTOR, 1 - days / MEMORY_DECAY_DAYS)


def _is_guest(conn, user_id: int) -> bool:
    try:
        row = conn.execute(
            "SELECT is_guest FROM users WHERE id = ?", (int(user_id),)
        ).fetchone()
    except Exception:  # noqa: BLE001
        return False
    return bool(row and row["is_guest"])


def _upsert_memory(
    conn,
    user_id: int,
    memory_type: str,
    memory_key: str,
    score: int,
    quote: str,
    interview_id: int,
    job_title: str,
    now: str,
) -> None:
    row = conn.execute(
        "SELECT id, score, count, quote FROM user_agent_memory "
        "WHERE user_id = ? AND memory_type = ? AND memory_key = ?",
        (int(user_id), memory_type, memory_key),
    ).fetchone()
    if row:
        old_count = int(row["count"] or 0)
        new_count = old_count + 1
        if memory_type == "knowledge":
            new_score = round((int(row["score"] or 0) * old_count + int(score)) / new_count)
        else:
            new_score = int(score)
        conn.execute(
            "UPDATE user_agent_memory SET score = ?, count = ?, quote = ?, "
            "interview_id = ?, job_title = ?, updated_at = ? WHERE id = ?",
            (
                new_score,
                new_count,
                (quote or row["quote"] or "")[:500],
                int(interview_id),
                _clip(job_title, 128),
                now,
                row["id"],
            ),
        )
        return
    conn.execute(
        "INSERT INTO user_agent_memory (user_id, memory_type, memory_key, score, "
        "count, quote, interview_id, job_title, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?, ?)",
        (
            int(user_id),
            memory_type,
            _clip(memory_key, 128),
            int(score),
            (quote or "")[:500],
            int(interview_id),
            _clip(job_title, 128),
            now,
            now,
        ),
    )


def record_memory(
    conn,
    user_id: int | None,
    interview_id: int,
    job_title: str,
    extra: dict,
    questions: list[dict] | None = None,
) -> None:
    """报告生成后写入跨场记忆：知识点掌握度、错误模式与上次原话。

    游客不写入；写入失败不影响报告主流程。
    """
    if not user_id or _is_guest(conn, user_id):
        return
    now = _now()
    try:
        points = [
            item
            for item in (extra.get("knowledge_points") or [])
            if str(item.get("name") or "").strip()
        ]
        for point in points[:8]:
            name = str(point["name"]).strip()
            _upsert_memory(
                conn,
                user_id,
                "knowledge",
                name,
                int(point.get("score") or 0),
                _quote_for(conn, interview_id, name),
                interview_id,
                job_title or "",
                now,
            )
        for pattern in (extra.get("error_patterns") or [])[:6]:
            name = str(pattern.get("name") or "").strip()
            if not name:
                continue
            _upsert_memory(
                conn,
                user_id,
                "error_pattern",
                name,
                0,
                str(pattern.get("quote") or "") or _gap_quote(
                    conn, interview_id, str(pattern.get("gap") or "")
                ),
                interview_id,
                job_title or "",
                now,
            )
    except Exception:  # noqa: BLE001 - 记忆写入失败不影响报告
        return


def read_memory(conn, user_id: int | None) -> list[dict]:
    """读取用户记忆并按时间衰减计算有效权重。"""
    if not user_id:
        return []
    try:
        rows = conn.execute(
            "SELECT * FROM user_agent_memory WHERE user_id = ? "
            "ORDER BY updated_at DESC, id DESC LIMIT 50",
            (int(user_id),),
        ).fetchall()
    except Exception:  # noqa: BLE001
        return []
    items: list[dict] = []
    for row in rows:
        factor = _decay_factor(row["updated_at"] or "")
        score = int(row["score"] or 0)
        count = int(row["count"] or 0)
        if row["memory_type"] == "knowledge":
            effective = 60 + (score - 60) * factor
        else:
            effective = count * factor
        items.append(
            {
                "memory_type": row["memory_type"],
                "name": row["memory_key"],
                "score": score,
                "count": count,
                "quote": row["quote"] or "",
                "interview_id": row["interview_id"],
                "job_title": row["job_title"] or "",
                "updated_at": row["updated_at"] or "",
                "decay_factor": round(factor, 3),
                "effective_score": round(effective, 2),
            }
        )
    return items


def memory_snapshot(conn, user_id: int | None) -> dict | None:
    """跨场次记忆：最薄弱知识点 + 上次卡点 + 原话 + 来源岗位与时间。"""
    items = read_memory(conn, user_id)
    knowledge = [item for item in items if item["memory_type"] == "knowledge"]
    if knowledge:
        weakest = min(
            knowledge,
            key=lambda item: (
                item["effective_score"],
                -item["count"],
                item["name"],
            ),
        )
        snapshot = {
            "weak_point": {
                "name": weakest["name"],
                "score": weakest["score"],
                "count": weakest["count"],
                "effective_score": weakest["effective_score"],
            },
            "interview_id": weakest["interview_id"],
            "job_title": weakest["job_title"] or "模拟面试",
            "created_at": weakest["updated_at"],
            "quote": weakest["quote"],
            "source": "user_agent_memory",
        }
        patterns = [
            item for item in items if item["memory_type"] == "error_pattern"
        ]
        if patterns:
            top = max(
                patterns,
                key=lambda item: (item["effective_score"], item["updated_at"]),
            )
            snapshot["error_pattern"] = {
                "name": top["name"],
                "count": top["count"],
                "quote": top["quote"],
                "effective_count": top["effective_score"],
            }
        return snapshot

    # 旧数据兜底：从上一场报告即时推导记忆，保证升级后不丢历史。
    found = _latest_report(conn, user_id)
    if not found:
        return None
    row, point = found
    return {
        "weak_point": point,
        "interview_id": row["interview_id"],
        "job_title": row["job_title"] or "模拟面试",
        "created_at": row["interview_created_at"] or row["report_created_at"],
        "quote": _quote_for(conn, row["interview_id"], point["name"]),
        "source": "report_fallback",
    }


def last_weak_point(conn, user_id: int | None) -> dict | None:
    """读取跨场记忆中最薄弱的知识点；无记忆时回退上一场报告。"""
    snapshot = memory_snapshot(conn, user_id)
    return snapshot["weak_point"] if snapshot else None


__all__ = [
    "add",
    "list_for_interview",
    "engine_meta",
    "last_weak_point",
    "memory_snapshot",
    "record_memory",
    "read_memory",
]
