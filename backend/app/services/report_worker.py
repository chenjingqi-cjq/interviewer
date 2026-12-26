"""报告异步生成 worker：后台线程构建报告并维护内存进度。"""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime

from ..config import get_env
from ..db import db_session, dumps
from . import agent_trace, content_guard, interviewer, wrong_book

logger = logging.getLogger("app.services.report_worker")


def _worker_slots() -> int:
    try:
        return max(1, min(8, int(get_env("REPORT_WORKER_CONCURRENCY", "2"))))
    except (TypeError, ValueError):
        return 2


# 并发闸门：报告生成会调 LLM 并各自占用一条数据库连接，超时清扫一次可能排队几十份，
# 不设上限会同时打满上游与连接池，反而把正在作答的请求拖慢。
_SLOTS = threading.BoundedSemaphore(_worker_slots())

# 内存进度：{interview_id: {"progress": 0-100, "stage": str}}。
# 同时落库到 reports.progress，进程重启或刷新后由状态接口读库回退。
_PROGRESS: dict[int, dict] = {}
_PROGRESS_LOCK = threading.Lock()
STAGES = {
    0: "排队等待生成",
    10: "读取作答与维度汇总",
    30: "生成总评与改进建议",
    85: "整理训练计划与报告版本",
    100: "生成完成",
}

# 经验值：LLM 引擎下单次报告生成约 15 秒，fallback 引擎远快于此。
ESTIMATED_SECONDS = 15

# 真实耗时估算缓存：最近成功报告的平均耗时，60 秒内复用，避免每次轮询都聚合。
_ESTIMATE = {"value": float(ESTIMATED_SECONDS), "at": 0.0}


def stage_for(progress: int) -> str:
    """按进度返回所处阶段文案。"""
    threshold = 0
    for key in STAGES:
        if progress >= key:
            threshold = key
    return STAGES.get(threshold, "")


def estimate_seconds(conn) -> int:
    """用最近 20 份成功报告的「交卷 → 报告落库」平均耗时估计本次耗时。"""
    now = time.time()
    if now - _ESTIMATE["at"] < 60:
        return int(round(_ESTIMATE["value"]))
    rows = conn.execute(
        "SELECT i.finished_at, r.created_at FROM interviews i "
        "JOIN reports r ON r.interview_id = i.id AND r.is_current = 1 AND r.status = 'ready' "
        "WHERE i.finished_at IS NOT NULL AND i.finished_at != '' "
        "ORDER BY r.id DESC LIMIT 20"
    ).fetchall()
    durations = []
    for row in rows:
        try:
            start = datetime.fromisoformat(str(row["finished_at"]))
            end = datetime.fromisoformat(str(row["created_at"]))
        except (TypeError, ValueError):
            continue
        seconds = (end - start).total_seconds()
        if 0 <= seconds <= 300:
            durations.append(seconds)
    if durations:
        _ESTIMATE["value"] = sum(durations) / len(durations)
    _ESTIMATE["at"] = now
    return max(3, min(120, int(round(_ESTIMATE["value"]))))


def get_progress(interview_id: int) -> dict | None:
    with _PROGRESS_LOCK:
        entry = _PROGRESS.get(interview_id)
        return dict(entry) if entry is not None else None


def _persist_progress(report_id: int, progress: int) -> None:
    """进度落库；写失败只记日志，不影响报告生成。"""
    try:
        with db_session() as conn:
            conn.execute(
                "UPDATE reports SET progress = ?, progress_updated_at = ? WHERE id = ?",
                (progress, datetime.now().isoformat(timespec="seconds"), report_id),
            )
    except Exception:
        logger.exception("report_progress_persist_failed report=%s", report_id)


def _set_progress(interview_id: int, report_id: int, progress: int) -> None:
    with _PROGRESS_LOCK:
        _PROGRESS[interview_id] = {"progress": progress, "stage": stage_for(progress)}
    _persist_progress(report_id, progress)


def _clear_progress(interview_id: int) -> None:
    with _PROGRESS_LOCK:
        _PROGRESS.pop(interview_id, None)


def _build_report_content(conn, interview, question_rows) -> dict:
    """复用 interviews 模块的报告构建逻辑（含 fallback 引擎路径）。

    懒加载避免与 api.interviews 的循环导入；训练计划按知识点 Top3 生成，
    与同步路径保持一致。
    """
    from ..api import interviews as interviews_api

    language = interviews_api._language_of(interview)
    questions = [
        interviews_api._question_dict(item, language) for item in question_rows
    ]
    report = interviewer.build_report(dict(interview), questions, language=language)
    extra = interviews_api._report_extra(
        conn, interview, questions, report["dimension_scores"]
    )
    report["extra"].update(extra)
    interviews_api._ensure_training_plans(
        conn,
        interview["id"],
        report["extra"],
        interview["user_id"] if "user_id" in interview.keys() else None,
        language,
    )
    wrong_book.upsert_from_questions(
        conn,
        interview["user_id"] if "user_id" in interview.keys() else None,
        interview["id"],
        questions,
    )
    # 跨场记忆：知识点掌握度、错误模式与上次原话，供下一场出题复用。
    agent_trace.record_memory(
        conn,
        interview["user_id"] if "user_id" in interview.keys() else None,
        interview["id"],
        interview["job_title"] or "",
        report["extra"],
        questions,
    )
    return report


def _notify_once(conn, user_id: int, interview_id: int, job_title: str) -> None:
    """「报告已生成」通知只写一次：按用户 + 链接判重。"""
    from ..api.notifications import notify

    exists = conn.execute(
        "SELECT 1 FROM notifications WHERE user_id = ? AND type = 'report_ready' "
        "AND link = ? LIMIT 1",
        (user_id, f"#/report/{interview_id}"),
    ).fetchone()
    if exists:
        return
    notify(
        user_id,
        "report_ready",
        "面试报告已生成",
        f"「{job_title or '本次面试'}」的报告已生成，点击查看得分与改进建议。",
        f"#/report/{interview_id}",
        conn=conn,
    )


def _run(interview_id: int, report_id: int, user_id: int | None) -> None:
    _SLOTS.acquire()
    try:
        _set_progress(interview_id, report_id, 10)
        with db_session() as conn:
            interview = conn.execute(
                "SELECT * FROM interviews WHERE id = ?", (interview_id,)
            ).fetchone()
            question_rows = conn.execute(
                "SELECT * FROM questions WHERE interview_id = ? ORDER BY idx",
                (interview_id,),
            ).fetchall()
            if interview is None:
                raise RuntimeError(f"interview {interview_id} not found")
            _set_progress(interview_id, report_id, 30)
            report = _build_report_content(conn, interview, question_rows)
            _set_progress(interview_id, report_id, 85)
            conn.execute(
                "UPDATE reports SET total_score = ?, dimension_scores_json = ?, "
                "strengths_json = ?, weaknesses_json = ?, suggestions_json = ?, "
                "hire_verdict = ?, engine = ?, extra_json = ?, status = 'ready' "
                "WHERE id = ?",
                (
                    report["total_score"],
                    dumps(report["dimension_scores"]),
                    dumps(report["strengths"]),
                    dumps(report["weaknesses"]),
                    dumps(report["suggestions"]),
                    report["hire_verdict"],
                    report["engine"],
                    dumps(report["extra"]),
                    report_id,
                ),
            )
            if user_id is not None:
                _notify_once(
                    conn, user_id, interview_id, interview["job_title"] or ""
                )
            # 报告落库即检查敏感词，命中则进入待审队列（避免事后全量扫描）。
            content_guard.enqueue_report_moderation(
                conn,
                report_id,
                interview_id,
                f"{dumps(report['suggestions'])} {dumps(report['extra'])}",
            )
        _set_progress(interview_id, report_id, 100)
    except Exception:
        logger.exception("report_generation_failed interview=%s", interview_id)
        try:
            with db_session() as conn:
                conn.execute(
                    "UPDATE reports SET status = 'failed' WHERE id = ?", (report_id,)
                )
        except Exception:
            logger.exception(
                "report_generation_mark_failed interview=%s", interview_id
            )
    finally:
        _clear_progress(interview_id)
        _SLOTS.release()


def start_report_generation(
    interview_id: int, report_id: int, user_id: int | None
) -> None:
    """启动后台线程生成报告；调用方需先提交占位行事务，保证线程内可见。"""
    _set_progress(interview_id, report_id, 0)
    thread = threading.Thread(
        target=_run,
        args=(interview_id, report_id, user_id),
        daemon=True,
        name=f"report-worker-{interview_id}",
    )
    thread.start()


def resume_interrupted_generations() -> int:
    """启动时把上个进程中断的当前报告重新入队。

    本服务是单进程 uvicorn，启动阶段不会已有活跃 worker，因此所有
    is_current=1 且仍为 generating 的报告都可以安全重跑。重跑会覆盖原占位行；
    进度时间戳同时刷新，避免刚恢复又被补偿任务按旧时间误判失败。
    """
    with db_session() as conn:
        rows = conn.execute(
            "SELECT r.id AS report_id, r.interview_id, i.user_id "
            "FROM reports r JOIN interviews i ON i.id = r.interview_id "
            "WHERE r.status = 'generating' AND r.is_current = 1 "
            "ORDER BY r.id ASC"
        ).fetchall()
    ids = []
    for row in rows:
        report_id = int(row["report_id"])
        ids.append(report_id)
        try:
            start_report_generation(
                int(row["interview_id"]),
                report_id,
                int(row["user_id"]) if row["user_id"] is not None else None,
            )
        except Exception:
            logger.exception("report_recovery_enqueue_failed report=%s", report_id)
    if ids:
        logger.info("report_recovery_requeued count=%s report_ids=%s", len(ids), ids[:20])
    return len(ids)
