"""核心埋点事件记录：白名单事件统一写入 analytics_events。"""

from __future__ import annotations

from datetime import datetime

from ..db import db_session, dumps

EVENT_NAMES = (
    "home_view",
    "interview_created",
    "answer_first",
    "interview_finished",
    "report_viewed",
    "interview_retry",
    "report_exported",
    "training_done",
    # 体验链路新增事件：页面访问、样例报告、入口点击、准备与放弃、极速体验、
    # 跳过题目、中途退出、报告停留、反馈与分享，均为行为事件，不含 PII。
    "page_view",
    "sample_report_view",
    "entry_click",
    "start_view",
    "start_step",
    "start_begin",
    "prepare_start",
    "prepare_abandon",
    "quick_start",
    "question_skip",
    "interview_abandon",
    "report_dwell",
    "feedback_open",
    "share_click",
    # 报告页复练：与单题重答 interview_retry 区分，用于漏斗最后一步。
    "retry_from_report",
    # 语音作答选择与降级、极速模式轻量追问。
    "voice_mode_selected",
    "voice_fallback",
    "followup_triggered",
    "followup_answered",
    "followup_skip",
    # 实时语音回合耗时：first_audio_ms / latency_ms 供后台健康页读取。
    "voice_turn",
    # 报告后下一步分流点击：source 记录分数段与动作。
    "next_action_click",
)

EVENT_LABELS = {
    "home_view": "首页访问",
    "interview_created": "创建面试",
    "answer_first": "开始作答",
    "interview_finished": "完成面试",
    "report_viewed": "查看报告",
    "interview_retry": "再次练习",
    "report_exported": "导出报告",
    "training_done": "训练打卡",
    "page_view": "页面访问",
    "sample_report_view": "查看样例报告",
    "entry_click": "点击体验入口",
    "start_view": "进入排练设置",
    "start_step": "切换排练步骤",
    "start_begin": "发起排练",
    "prepare_start": "开始准备",
    "prepare_abandon": "准备页放弃",
    "quick_start": "开始极速体验",
    "question_skip": "跳过题目",
    "interview_abandon": "中途退出面试",
    "report_dwell": "报告页停留",
    "feedback_open": "打开反馈",
    "share_click": "点击分享",
    "retry_from_report": "报告复练",
    "voice_mode_selected": "选择作答方式",
    "voice_fallback": "语音降级文字",
    "followup_triggered": "触发追问",
    "followup_answered": "回答追问",
    "followup_skip": "跳过追问",
    "voice_turn": "语音回合耗时",
    "next_action_click": "报告下一步点击",
}


def record_event(
    user_id: int | None,
    name: str,
    props: dict | None = None,
    interview_id: int | None = None,
    conn=None,
) -> bool:
    """记录事件；名称不在白名单时返回 False。"""
    if name not in EVENT_NAMES:
        return False
    values = (
        user_id,
        name,
        dumps(props or {}),
        interview_id,
        datetime.now().isoformat(timespec="seconds"),
    )
    sql = (
        "INSERT INTO analytics_events (user_id, name, props_json, interview_id, "
        "created_at) VALUES (?, ?, ?, ?, ?)"
    )
    try:
        if conn is not None:
            conn.execute(sql, values)
            return True
        with db_session() as session:
            session.execute(sql, values)
        return True
    except Exception:
        return False
