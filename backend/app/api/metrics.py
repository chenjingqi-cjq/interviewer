"""运营健康度指标：按 7/30 天实时聚合 7 项 KPI、日趋势与样本量。

口径说明（与 Spec「健康度看板」一致）：
- 创建成功率：区间内有报告记录的面试数 / 区间内面试数
- 完成率：interview_finished 事件去重面试数 / 区间内面试数
- 报告成功率：区间内的已就绪报告数 / 区间内完成面试数
- 报告 P95 时长：reports.created_at 与 interviews.finished_at 的差值（毫秒）
- 满意度：report_feedback.satisfaction 在 1..5 区间的均值
- 7 日复练率：区间内面试数 ≥2 的用户数 / ≥1 的用户数
- 平均分提升：同一用户按时间排序后第二场与第一场六维均分差
全部为实时 SQL，不维护汇总表。
"""

from __future__ import annotations

import math
from datetime import datetime, time, timedelta

from fastapi import APIRouter, Depends, Query

from ..db import db_session, loads
from ..models import error_response
from .admin_content import require_permission_view
from .auth import require_admin

router = APIRouter(
    prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)]
)


def _rate(numerator: int, denominator: int):
    """百分比保留两位小数；分母为 0 时返回 None（前端展示样本不足）。"""
    if not denominator:
        return None
    return round(numerator / denominator * 100, 2)


def _p95(values: list[float]):
    """P95：最近秩法，样本为空返回 None。"""
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil(0.95 * len(ordered)) - 1))
    return round(ordered[index], 2)


def _duration_ms(start: str | None, end: str | None):
    """两个 ISO 时间字符串的毫秒差；解析失败或倒序返回 None。"""
    if not start or not end:
        return None
    try:
        begin = datetime.fromisoformat(str(start))
        finish = datetime.fromisoformat(str(end))
    except (TypeError, ValueError):
        return None
    delta = (finish - begin).total_seconds() * 1000
    return delta if delta >= 0 else None


def _dimension_average(raw: str | None):
    """六维得分均分；维度缺失或不是数值时跳过。"""
    scores = loads(raw, {})
    if not isinstance(scores, dict):
        return None
    values = [
        float(value)
        for value in scores.values()
        if isinstance(value, (int, float)) and not isinstance(value, bool)
    ]
    if not values:
        return None
    return sum(values) / len(values)


@router.get("/metrics/latency")
def admin_latency(
    top: int = Query(8, ge=1, le=20),
    _admin: dict = Depends(require_permission_view("ops")),
):
    """接口耗时与慢 SQL 只读视图：取最近内存样本，不查库。"""
    from ..services import perf

    return perf.snapshot(top)


@router.get("/metrics")
def admin_metrics(
    days: int = Query(30),
    _admin: dict = Depends(require_permission_view("ops")),
):
    """返回 KPI、日趋势与样本量；days 仅支持 7 或 30。"""
    if days not in (7, 30):
        return error_response("INVALID_ARGUMENT", "days 仅支持 7 或 30", 422)

    now = datetime.now()
    start_date = (now - timedelta(days=days - 1)).date()
    cutoff = datetime.combine(start_date, time.min).isoformat(timespec="seconds")

    with db_session() as conn:
        interviews_total = int(
            conn.execute(
                "SELECT COUNT(*) FROM interviews WHERE created_at >= ?", (cutoff,)
            ).fetchone()[0]
            or 0
        )
        interviews_with_report = int(
            conn.execute(
                "SELECT COUNT(DISTINCT interview_id) FROM reports "
                "WHERE interview_id IN (SELECT id FROM interviews WHERE created_at >= ?)",
                (cutoff,),
            ).fetchone()[0]
            or 0
        )
        completed_interviews = int(
            conn.execute(
                "SELECT COUNT(*) FROM interviews "
                "WHERE created_at >= ? AND status = 'finished'",
                (cutoff,),
            ).fetchone()[0]
            or 0
        )
        # 完成率分子：interview_finished 事件去重后的面试数（与区间内面试同批）。
        finished_events = int(
            conn.execute(
                "SELECT COUNT(DISTINCT interview_id) FROM analytics_events "
                "WHERE name = 'interview_finished' AND interview_id IS NOT NULL "
                "AND created_at >= ? "
                "AND interview_id IN (SELECT id FROM interviews WHERE created_at >= ?)",
                (cutoff, cutoff),
            ).fetchone()[0]
            or 0
        )
        ready_reports = int(
            conn.execute(
                "SELECT COUNT(DISTINCT r.interview_id) FROM reports r "
                "JOIN interviews i ON i.id = r.interview_id "
                "WHERE i.created_at >= ? AND r.status = 'ready'",
                (cutoff,),
            ).fetchone()[0]
            or 0
        )
        reports_total = int(
            conn.execute(
                "SELECT COUNT(*) FROM reports r JOIN interviews i ON i.id = r.interview_id "
                "WHERE i.created_at >= ?",
                (cutoff,),
            ).fetchone()[0]
            or 0
        )
        feedback_total = int(
            conn.execute(
                "SELECT COUNT(*) FROM report_feedback WHERE created_at >= ?", (cutoff,)
            ).fetchone()[0]
            or 0
        )
        satisfaction_row = conn.execute(
            "SELECT AVG(satisfaction), COUNT(*) FROM report_feedback "
            "WHERE satisfaction BETWEEN 1 AND 5 AND created_at >= ?",
            (cutoff,),
        ).fetchone()
        satisfaction_avg = (
            round(float(satisfaction_row[0]), 2)
            if satisfaction_row[0] is not None
            else None
        )

        # 复练率：区间内同一用户面试场次数分布。
        user_counts = conn.execute(
            "SELECT user_id, COUNT(*) AS cnt FROM interviews "
            "WHERE created_at >= ? AND user_id IS NOT NULL GROUP BY user_id",
            (cutoff,),
        ).fetchall()
        users_once = len(user_counts)
        users_retry = sum(1 for row in user_counts if int(row["cnt"] or 0) >= 2)

        # 报告生成耗时 P95：取已就绪报告与面试结束时间的差值。
        duration_rows = conn.execute(
            "SELECT i.finished_at, r.created_at FROM reports r "
            "JOIN interviews i ON i.id = r.interview_id "
            "WHERE i.created_at >= ? AND r.status = 'ready' AND r.is_current = 1 "
            "AND i.finished_at IS NOT NULL",
            (cutoff,),
        ).fetchall()
        durations = [
            value
            for value in (
                _duration_ms(row["finished_at"], row["created_at"])
                for row in duration_rows
            )
            if value is not None
        ]

        # 平均分提升：同一用户按面试时间排序，第二场与第一场六维均分差。
        report_rows = conn.execute(
            "SELECT i.user_id, i.id AS interview_id, i.created_at, "
            "r.dimension_scores_json FROM interviews i "
            "JOIN reports r ON r.interview_id = i.id "
            "WHERE i.created_at >= ? AND i.user_id IS NOT NULL "
            "AND r.status = 'ready' AND r.is_current = 1 "
            "ORDER BY i.user_id, i.created_at, i.id",
            (cutoff,),
        ).fetchall()

        # 日趋势：分别按天聚合面试数、报告数与满意度。
        interview_day_rows = conn.execute(
            "SELECT LEFT(created_at, 10) AS d, COUNT(*) AS cnt FROM interviews "
            "WHERE created_at >= ? GROUP BY LEFT(created_at, 10)",
            (cutoff,),
        ).fetchall()
        report_day_rows = conn.execute(
            "SELECT LEFT(created_at, 10) AS d, COUNT(*) AS cnt FROM reports "
            "WHERE created_at >= ? GROUP BY LEFT(created_at, 10)",
            (cutoff,),
        ).fetchall()
        satisfaction_day_rows = conn.execute(
            "SELECT LEFT(created_at, 10) AS d, AVG(satisfaction) AS avg_value "
            "FROM report_feedback WHERE satisfaction BETWEEN 1 AND 5 "
            "AND created_at >= ? GROUP BY LEFT(created_at, 10)",
            (cutoff,),
        ).fetchall()

    # 按用户归并已就绪报告，计算首场与第二场的六维均分差。
    reports_by_user: dict[int, list[float]] = {}
    for row in report_rows:
        average = _dimension_average(row["dimension_scores_json"])
        if average is None:
            continue
        reports_by_user.setdefault(int(row["user_id"]), []).append(average)
    gains = [
        averages[1] - averages[0]
        for averages in reports_by_user.values()
        if len(averages) >= 2
    ]
    score_gain_avg = round(sum(gains) / len(gains), 2) if gains else None

    interview_days = {row["d"]: int(row["cnt"] or 0) for row in interview_day_rows}
    report_days = {row["d"]: int(row["cnt"] or 0) for row in report_day_rows}
    satisfaction_days = {
        row["d"]: (round(float(row["avg_value"]), 2) if row["avg_value"] is not None else None)
        for row in satisfaction_day_rows
    }
    trend = []
    for offset in range(days):
        day = (start_date + timedelta(days=offset)).isoformat()
        trend.append(
            {
                "date": day,
                "interviews": interview_days.get(day, 0),
                "reports": report_days.get(day, 0),
                "satisfaction": satisfaction_days.get(day),
            }
        )

    return {
        "kpi": {
            "create_success_rate": _rate(interviews_with_report, interviews_total),
            "finish_rate": _rate(finished_events, interviews_total),
            "report_success_rate": _rate(ready_reports, completed_interviews),
            "report_p95_ms": _p95(durations),
            "satisfaction_avg": satisfaction_avg,
            "retry_7d_rate": _rate(users_retry, users_once),
            "score_gain_avg": score_gain_avg,
        },
        "trend": trend,
        "samples": {
            "interviews": interviews_total,
            "reports": reports_total,
            "feedback": feedback_total,
        },
    }
