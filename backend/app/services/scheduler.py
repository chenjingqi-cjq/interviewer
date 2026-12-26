"""内存定时任务调度器：按 scheduled_jobs 配置周期执行，执行记录落 job_runs。"""

from __future__ import annotations

import logging
import threading
import uuid
from datetime import date, datetime, timedelta

from ..db import db_session, dumps
from . import push as push_service
from . import retention
from .training import DUE_CLAUSE

logger = logging.getLogger("app.scheduler")

CHECK_INTERVAL_SECONDS = 30
# 执行权租约：任务运行期间即使超过 interval，也不会被下一个 tick 并发重跑。
LEASE_MINUTES = 10
REPORT_GENERATING_TIMEOUT_MINUTES = 10
REMINDER_IDLE_DAYS = 3
# 对外承诺：用户反馈 7 天内处理；超时后每天提醒管理员一次。
FEEDBACK_SLA_DAYS = 7

_stop_event = threading.Event()
_started = False
_start_lock = threading.Lock()


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _job_report_compensation() -> dict:
    """扫描 status='generating' 超 10 分钟的报告，置为 failed 等待重新生成。"""
    with db_session() as conn:
        cutoff = (
            datetime.now() - timedelta(minutes=REPORT_GENERATING_TIMEOUT_MINUTES)
        ).isoformat(timespec="seconds")
        ids = [
            int(row[0])
            for row in conn.execute(
                "SELECT id FROM reports WHERE status = 'generating' "
                "AND created_at < ? "
                "AND (progress_updated_at IS NULL OR progress_updated_at < ?)",
                (cutoff, cutoff),
            ).fetchall()
        ]
        for report_id in ids:
            conn.execute(
                "UPDATE reports SET status = 'failed' WHERE id = ? "
                "AND status = 'generating'",
                (report_id,),
            )
    return {"failed_count": len(ids), "report_ids": ids[:20]}


def _job_data_stats() -> dict:
    """统计当日面试、报告与活跃用户数，结果写入 job_runs.detail。"""
    today = date.today().isoformat()
    day_start = f"{today}T00:00:00"
    with db_session() as conn:
        interviews = int(
            conn.execute(
                "SELECT COUNT(*) FROM interviews WHERE created_at >= ?", (day_start,)
            ).fetchone()[0]
        )
        reports = int(
            conn.execute(
                "SELECT COUNT(*) FROM reports WHERE created_at >= ?", (day_start,)
            ).fetchone()[0]
        )
        active_users = int(
            conn.execute(
                "SELECT COUNT(DISTINCT user_id) FROM analytics_events "
                "WHERE created_at >= ? AND user_id IS NOT NULL",
                (day_start,),
            ).fetchone()[0]
        )
    return {
        "date": today,
        "interviews": interviews,
        "reports": reports,
        "active_users": active_users,
    }


def _job_expiry_cleanup() -> dict:
    """按保留策略清理过期埋点、审计日志与到期注销用户。"""
    return retention.cleanup()


def _job_reminder() -> dict:
    """给 3 天未练习且有待完成训练计划的用户写训练提醒通知（每日最多一条）。"""
    now = _now()
    idle_cutoff = (
        datetime.now() - timedelta(days=REMINDER_IDLE_DAYS)
    ).isoformat(timespec="seconds")
    day_start = f"{date.today().isoformat()}T00:00:00"
    notified = 0
    push_targets = []
    with db_session() as conn:
        user_ids = [
            int(row[0])
            for row in conn.execute(
                "SELECT DISTINCT user_id FROM training_plans "
                f"WHERE status != 2 AND user_id IS NOT NULL AND {DUE_CLAUSE}"
            ).fetchall()
        ]
        for user_id in user_ids:
            last_practice = conn.execute(
                "SELECT MAX(created_at) FROM interviews WHERE user_id = ?",
                (user_id,),
            ).fetchone()[0]
            last_done = conn.execute(
                "SELECT MAX(done_at) FROM training_plans "
                "WHERE user_id = ? AND status = 2",
                (user_id,),
            ).fetchone()[0]
            # 打卡完成也算练习，避免用户天天训练却因没开新面试被误提醒。
            recent = [item for item in (last_practice, last_done) if item]
            last_practice = max(recent) if recent else None
            if last_practice and last_practice >= idle_cutoff:
                continue
            exists = conn.execute(
                "SELECT 1 FROM notifications WHERE user_id = ? AND type = 'training' "
                "AND created_at >= ? LIMIT 1",
                (user_id, day_start),
            ).fetchone()
            if exists is not None:
                continue
            pending = int(
                conn.execute(
                    "SELECT COUNT(*) FROM training_plans "
                    f"WHERE user_id = ? AND status != 2 AND {DUE_CLAUSE}",
                    (user_id,),
                ).fetchone()[0]
            )
            conn.execute(
                "INSERT INTO notifications (user_id, type, title, body, link, "
                "is_read, created_at) VALUES (?, 'training', ?, ?, '#/home', 0, ?)",
                (
                    user_id,
                    "该回来练习了",
                    f"你已 {REMINDER_IDLE_DAYS} 天未练习，还有 {pending} 个训练任务待完成。",
                    now,
                ),
            )
            notified += 1
            push_targets.append((user_id, pending))
    # 站内通知已落库，再尝试桌面推送；未订阅或推送失败不影响站内消息。
    pushed = 0
    for user_id, pending in push_targets:
        try:
            result = push_service.send_to_user(
                user_id,
                "该回来练习了",
                f"你已 {REMINDER_IDLE_DAYS} 天未练习，还有 {pending} 个训练任务待完成。",
                "/#/home",
            )
            if result.get("sent"):
                pushed += 1
        except Exception:
            logger.exception("push_reminder_failed user_id=%s", user_id)
    return {"notified": notified, "pushed": pushed}


def _job_feedback_sla() -> dict:
    """扫描超过 7 天仍未处理的用户反馈，每天提醒管理员一次。"""
    now = _now()
    cutoff = (
        datetime.now() - timedelta(days=FEEDBACK_SLA_DAYS)
    ).isoformat(timespec="seconds")
    day_start = f"{date.today().isoformat()}T00:00:00"
    notified = 0
    with db_session() as conn:
        overdue = int(
            conn.execute(
                "SELECT COUNT(*) FROM feedback WHERE status = 'pending' "
                "AND created_at < ?",
                (cutoff,),
            ).fetchone()[0]
        )
        if not overdue:
            return {"overdue": 0, "notified": 0}
        admin_ids = [
            int(row[0])
            for row in conn.execute(
                "SELECT id FROM users WHERE role = 'admin' ORDER BY id"
            ).fetchall()
        ]
        for user_id in admin_ids:
            exists = conn.execute(
                "SELECT 1 FROM notifications WHERE user_id = ? "
                "AND type = 'feedback_sla' AND created_at >= ? LIMIT 1",
                (user_id, day_start),
            ).fetchone()
            if exists is not None:
                continue
            conn.execute(
                "INSERT INTO notifications (user_id, type, title, body, link, "
                "is_read, created_at) VALUES (?, 'feedback_sla', ?, ?, '#/admin', 0, ?)",
                (
                    user_id,
                    "有用户反馈超过 7 天未处理",
                    f"当前有 {overdue} 条反馈已超过 {FEEDBACK_SLA_DAYS} 天处理时限。",
                    now,
                ),
            )
            notified += 1
    return {"overdue": overdue, "notified": notified}


JOB_HANDLERS = {
    "report_compensation": _job_report_compensation,
    "data_stats": _job_data_stats,
    "expiry_cleanup": _job_expiry_cleanup,
    "reminder": _job_reminder,
    "feedback_sla": _job_feedback_sla,
}


def run_job(job_id: int) -> dict:
    """立即执行一次定时任务并落执行记录；返回执行结果。"""
    started_at = _now()
    with db_session() as conn:
        job = conn.execute(
            "SELECT * FROM scheduled_jobs WHERE id = ?", (job_id,)
        ).fetchone()
    if job is None:
        return {"job_id": job_id, "result": "failed", "detail": "任务不存在"}

    handler = JOB_HANDLERS.get(job["job_type"])
    result = "success"
    detail: dict = {}
    try:
        if handler is None:
            raise ValueError(f"未知任务类型: {job['job_type']}")
        payload = handler()
        detail = payload if isinstance(payload, dict) else {"result": payload}
    except Exception as exc:  # 任务失败也要落记录，不影响调度循环。
        logger.exception("scheduled_job_failed job_id=%s", job_id)
        result = "failed"
        detail = {"error": str(exc)}

    finished_at = _now()
    with db_session() as conn:
        cursor = conn.execute(
            "INSERT INTO job_runs (job_id, started_at, finished_at, result, detail) "
            "VALUES (?, ?, ?, ?, ?)",
            (job_id, started_at, finished_at, result, dumps(detail)[:500]),
        )
        conn.execute(
            "UPDATE scheduled_jobs SET last_run_at = ?, last_result = ?, "
            "claim_token = NULL WHERE id = ?",
            (finished_at, result, job_id),
        )
    return {
        "job_id": job_id,
        "run_id": int(cursor.lastrowid),
        "result": result,
        "detail": detail,
        "started_at": started_at,
        "finished_at": finished_at,
    }


def _due_jobs() -> list[tuple[int, str | None, str | None]]:
    """返回到点任务及其上次执行时间与执行权令牌（用于 CAS 抢占）。"""
    now = datetime.now()
    due: list[tuple[int, str | None, str | None]] = []
    with db_session() as conn:
        rows = conn.execute(
            "SELECT id, interval_minutes, last_run_at, claim_token "
            "FROM scheduled_jobs WHERE enabled = 1"
        ).fetchall()
    for row in rows:
        last_run_at = row["last_run_at"]
        token = row["claim_token"]
        last_run = None
        if last_run_at:
            try:
                last_run = datetime.fromisoformat(last_run_at)
            except ValueError:
                last_run = None
        # 已有执行权且仍在租约内：即使任务运行超过 interval，也不让下一个 tick 重跑。
        if token and last_run is not None and now - last_run < timedelta(minutes=LEASE_MINUTES):
            continue
        if last_run is None:
            due.append((int(row["id"]), None, token))
            continue
        if now - last_run >= timedelta(minutes=int(row["interval_minutes"])):
            due.append((int(row["id"]), last_run_at, token))
    return due


def _claim_job(job_id: int, expected_last_run: str | None, expected_token: str | None) -> bool:
    """CAS 抢占执行权：多实例并发时只有一个能拿到，避免任务重复执行。

    抢占成功同时把 last_run_at 前移到现在，形成执行租约：任务运行超过一个检查间隔时，
    下一个 tick 也不会再次抢到同一任务。
    """
    token = uuid.uuid4().hex
    with db_session() as conn:
        cursor = conn.execute(
            "UPDATE scheduled_jobs SET claim_token = ?, last_run_at = ? "
            "WHERE id = ? AND enabled = 1 "
            "AND COALESCE(last_run_at, '') = ? AND COALESCE(claim_token, '') = ?",
            (token, _now(), job_id, expected_last_run or "", expected_token or ""),
        )
        return cursor.rowcount == 1


def _loop() -> None:
    while not _stop_event.is_set():
        try:
            for job_id, last_run_at, token in _due_jobs():
                # 抢不到执行权说明其他实例已接手，跳过即可。
                if _claim_job(job_id, last_run_at, token):
                    run_job(job_id)
        except Exception:
            logger.exception("scheduler_tick_failed")
        _stop_event.wait(CHECK_INTERVAL_SECONDS)


def start() -> None:
    """启动后台调度线程（幂等）；失败不影响应用启动。"""
    global _started
    with _start_lock:
        if _started:
            return
        _started = True
    thread = threading.Thread(target=_loop, name="scheduler", daemon=True)
    thread.start()
