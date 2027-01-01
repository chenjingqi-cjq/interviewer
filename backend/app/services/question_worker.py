"""题面改写后台 worker：创建面试时先返回本地题库题，LLM 改写结果稍后回填。

出题那一次 LLM 调用实测 8–10 秒，放在创建请求里用户只能干等。改成先落库题库原文、
创建接口立即返回，由本 worker 在用户的准备倒计时里把题面换成更贴简历的版本；
失败就保留题库原文，只是没有「已优化」标记，不影响作答。
"""

from __future__ import annotations

import logging
import threading

from ..config import get_env
from ..db import db_session, dumps, loads
from . import company_packs, interviewer

logger = logging.getLogger("app.services.question_worker")


def _worker_slots() -> int:
    try:
        return max(1, min(8, int(get_env("QUESTION_WORKER_CONCURRENCY", "2"))))
    except (TypeError, ValueError):
        return 2


# 与报告 worker 同样的思路：改写要调 LLM 并占一条连接，并发必须封顶。
_SLOTS = threading.BoundedSemaphore(_worker_slots())


def start_rewrite(interview_id: int, user_id: int | None = None) -> None:
    """提交一次改写任务；调用方需先提交创建事务，保证线程内读得到题目。"""
    thread = threading.Thread(
        target=_run,
        args=(interview_id, user_id),
        daemon=True,
        name=f"question-rewrite-{interview_id}",
    )
    thread.start()


def _set_status(conn, interview_id: int, settings: dict, status: str) -> None:
    merged = dict(settings or {})
    merged["rewrite_status"] = status
    conn.execute(
        "UPDATE interviews SET settings_json = ? WHERE id = ?",
        (dumps(merged), interview_id),
    )


def _run(interview_id: int, user_id: int | None) -> None:
    _SLOTS.acquire()
    try:
        _rewrite(interview_id)
    except Exception:
        logger.exception("question_rewrite_failed interview=%s", interview_id)
        try:
            with db_session() as conn:
                row = conn.execute(
                    "SELECT settings_json FROM interviews WHERE id = ?", (interview_id,)
                ).fetchone()
                if row is not None:
                    _set_status(
                        conn,
                        interview_id,
                        loads(row["settings_json"], {}) or {},
                        "failed",
                    )
        except Exception:
            logger.exception("question_rewrite_mark_failed interview=%s", interview_id)
    finally:
        _SLOTS.release()


def _rewrite(interview_id: int) -> None:
    first_new_text: str | None = None
    settings: dict = {}
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM interviews WHERE id = ?", (interview_id,)
        ).fetchone()
        if row is None:
            return
        settings = loads(row["settings_json"], {}) or {}
        if settings.get("rewrite_status") != "pending":
            return
        # 已经交卷 / 到期 / 删除的会话不再改写，避免和报告生成抢同一批题面。
        if row["status"] != "ongoing":
            _set_status(conn, interview_id, settings, "skipped")
            return

        rows = conn.execute(
            "SELECT q.id, q.idx, q.text, q.category, q.answer_text, "
            "k.name AS knowledge_point FROM questions q "
            "LEFT JOIN question_bank_items b ON b.id = q.bank_id "
            "LEFT JOIN knowledge_points k ON k.id = b.knowledge_point_id "
            "WHERE q.interview_id = ? ORDER BY q.idx",
            (interview_id,),
        ).fetchall()
        # 只改写还没作答的题：用户已经答过的内容不能被换掉。
        targets = [item for item in rows if not (item["answer_text"] or "").strip()]
        if not targets:
            _set_status(conn, interview_id, settings, "skipped")
            return

        resume_row = conn.execute(
            "SELECT parsed_json FROM resumes WHERE id = ?", (row["resume_id"],)
        ).fetchone()
        parsed = loads(resume_row["parsed_json"], {}) if resume_row else {}
        blueprint = loads(row["blueprint_json"], {}) or {}
        rewritten, engine = interviewer.rewrite_questions(
            [
                {
                    "text": item["text"],
                    "category": item["category"] or "technical",
                    "knowledge_point": item["knowledge_point"] or "",
                }
                for item in targets
            ],
            parsed or {},
            row["jd_text"] or "",
            domain=row["domain"] or "it",
            focus_knowledge=str(blueprint.get("focus_knowledge") or ""),
            company_pack=company_packs.get_pack(settings.get("company_pack")),
            language=settings.get("language") or "zh",
        )
        if engine == "fallback":
            _set_status(conn, interview_id, settings, "failed")
            return

        for item, question in zip(targets, rewritten):
            text = (question.get("text") or "").strip()
            if not text or text == item["text"]:
                continue
            conn.execute(
                "UPDATE questions SET text = ?, engine = ? WHERE id = ?",
                (text, engine, item["id"]),
            )
            if item["idx"] == 1:
                first_new_text = text
        conn.execute(
            "UPDATE interviews SET engine = ? WHERE id = ?", (engine, interview_id)
        )
        _set_status(conn, interview_id, settings, "ready")

    # 首题题面换掉了：提前合成语音，进面试间时不用现等。
    if first_new_text:
        _prewarm_first(first_new_text, settings)


def _prewarm_first(text: str, settings: dict) -> None:
    try:
        from . import tts

        if not tts.is_configured():
            return
        from ..api.interviews import _prewarm_tts

        _prewarm_tts(
            text,
            str(settings.get("voice") or "female_warm"),
            float(settings.get("rate") or 1.0),
        )
    except Exception:
        logger.debug("question_rewrite_tts_prewarm_failed", exc_info=True)
