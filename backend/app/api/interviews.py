"""面试会话、逐题作答、报告与删除接口。"""

from __future__ import annotations

import logging
import re
import secrets
import threading
import time
import uuid
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel

from ..db import IntegrityError, db_session, dumps, loads
from ..models import error_response
from ..services import analytics as analytics_service
from ..services import (
    agent_trace,
    coach,
    company_packs,
    content_guard,
    interviewer,
    question_bank,
    question_worker,
    report_worker,
    wrong_book,
    tts,
)
from ..services.cascade import purge_interviews, purge_recordings
from ..services.audit import write_audit
from ..services.interviewer import (
    DIMENSIONS,
    QUESTION_DIMENSION_LABELS,
)
from ..services.job_domain import detect_domain, domain_label
from ..services.settings import as_int, get_setting
from ..services.training import DUE_CLAUSE
from .auth import current_user

router = APIRouter(prefix="/api/interviews", tags=["interviews"])
logger = logging.getLogger("app.interviews")


class CreateInterviewRequest(BaseModel):
    resume_id: int
    jd_text: str = ""
    question_count: int = 6
    mode: str = "normal"
    difficulty: str = "adaptive"
    duration_minutes: int = 0
    job_title: str = ""
    settings: dict | None = None
    confirm_notice: bool = False
    client_token: str | None = None
    focus_knowledge: str | None = None
    # 留空时沿用 settings.language；显式传入才覆盖，避免旧前端只传 settings 时被强制成中文。
    language: str = ""
    # 多轮面试：按顺序传入轮次标签（如 ["HR 面", "业务面", "终面"]），长度大于 1 时启用。
    round_plan: list[str] | None = None
    # 极速模式：先用本地题库题建会话并立即返回，题面改写交给后台线程回填。
    defer_rewrite: bool = False


class FeedbackRequest(BaseModel):
    rating: str = "accurate"
    categories: list[str] = []
    message: str = ""
    satisfaction: int | None = None


class AnswerRequest(BaseModel):
    answer: str = ""
    code: str = ""
    follow_up_answer: str | None = None
    follow_up2_answer: str | None = None
    timeout: bool = False
    delivery: dict | None = None
    # 客户端正在作答的题号：用于幂等校验，防止响应丢失后的重试被记到下一题。
    question_index: int | None = None


class SkipRequest(BaseModel):
    question_index: int | None = None


class RetakeRequest(BaseModel):
    question_index: int | None = None


class FinishRequest(BaseModel):
    env_events: list[dict] | None = None


# 面试模式预设：题量与预计时长，题目内部仍按 30s 准备 / 180s 作答 / 90s 追问计时。
MODE_PRESETS = {
    "quick": {"label": "快速", "question_count": 5, "duration_minutes": 11},
    "standard": {"label": "标准", "question_count": 8, "duration_minutes": 20},
    "deep": {"label": "深度", "question_count": 12, "duration_minutes": 35},
    "practice": {"label": "专项练习", "question_count": 6, "duration_minutes": 10},
}
LEGACY_MODES = {"normal": "标准", "stress": "压力"}
DIFFICULTIES = {"basic": "初级", "mid": "中级", "hard": "高级", "adaptive": "自适应"}
PREP_SECONDS = 30
ANSWER_SECONDS = 180
FOLLOWUP_SECONDS = 90
TIMEOUT_ANSWER = "（超时未作答）"

# 面试设置（全部为选项，前端不提供自由输入）。
VOICE_PRESETS = {
    "female_warm": {"label": "女声 · 温和", "pitch": 1.0, "rate": 0.95},
    "female_bright": {"label": "女声 · 明亮", "pitch": 1.12, "rate": 1.05},
    "male_calm": {"label": "男声 · 沉稳", "pitch": 0.85, "rate": 0.95},
    "male_energetic": {"label": "男声 · 有力", "pitch": 0.92, "rate": 1.08},
    "female_en": {"label": "女声 · 英文", "pitch": 1.0, "rate": 1.0},
}
RATE_OPTIONS = (0.85, 1.0, 1.15)
PREP_OPTIONS = (15, 30, 45)
ANSWER_OPTIONS = (120, 180, 300)
FOLLOWUP_OPTIONS = (60, 90, 120)

DEFAULT_SETTINGS = {
    "persona": "warm_hr",
    "voice": "female_warm",
    "rate": 1.0,
    "subtitles": True,
    "dynamic_followup": True,
    "video_recording": False,
    "strict_timing": True,
    "speech_input": True,
    "dual_assessment": False,
    "panel": False,
    "prep_seconds": PREP_SECONDS,
    "answer_seconds": ANSWER_SECONDS,
    "followup_seconds": FOLLOWUP_SECONDS,
    "company_pack": "",
    "language": "zh",
}
LANGUAGES = {"zh": "中文", "en": "English", "bilingual": "中英双语"}

# 多轮面试的题目顺序偏好：同一套题按轮次重新排序，让 HR 面更偏动机与协作，
# 业务面更偏项目与技术，终面更偏动机、协作与问题解决。
_ROUND_CATEGORY_ORDER = {
    "hr": ("self_intro", "motivation", "collab", "problem_solving", "project", "technical", "design"),
    "business": ("project", "technical", "design", "problem_solving", "collab", "motivation", "self_intro"),
    "final": ("motivation", "collab", "problem_solving", "project", "design", "technical", "self_intro"),
}


def _round_kind(label: str) -> str:
    text = str(label or "")
    if any(word in text for word in ("终面", "主管", "总监", "final", "Final")):
        return "final"
    if any(word in text for word in ("HR", "人力", "hr")):
        return "hr"
    return "business"


def _order_for_round(questions: list[dict], label: str) -> list[dict]:
    order = _ROUND_CATEGORY_ORDER[_round_kind(label)]
    rank = {category: index for index, category in enumerate(order)}
    return sorted(
        questions,
        key=lambda item: rank.get(str(item.get("category") or ""), len(order)),
    )

CATEGORY_LABELS = coach.CATEGORY_LABELS


def _language_of(row) -> str:
    """面试语言：存储在 settings_json 中，老数据缺失时回退中文。"""
    return str(_settings_of(row).get("language") or "zh")


def _chunks(values: list[int], size: int = 200) -> list[list[int]]:
    """把批量查询的主键切成固定大小的批，避免 IN 语句过长。"""
    return [values[index : index + size] for index in range(0, len(values), size)]

NOTICE_ITEMS = [
    {"key": "device", "text": "建议使用 Chrome / Edge，并允许麦克风与摄像头权限；未开启视频录制时，摄像头仅本地预览。"},
    {"key": "privacy", "text": "简历与作答内容保存在部署本产品的服务器数据库中，不会上传或传输给第三方。"},
    {"key": "retry", "text": "同一道题可重录一次，重录以最后一次提交为准；跳过需二次确认。"},
    {"key": "scoring", "text": "评分由规则引擎与 AI 综合生成，仅用于练习参考，不构成录用结论。"},
]

# 自适应难度档位（升一档 / 降一档按此顺序）。
DIFFICULTY_ORDER = ("basic", "mid", "hard")
# 同岗位 24 小时创建次数上限（专项练习模式不计数也不受限）。
INTERVIEW_RATE_LIMIT = 3
RATE_LIMIT_WINDOW_HOURS = 24
# 环境事件白名单：仅提示，不影响评分。
ENV_EVENT_TYPES = {"back_switch", "face_missing", "multi_person"}
ENV_EVENT_MAX_COUNT = 50
# 重录次数上限：按模式区分，练习模式允许更多次打磨。
RETAKE_LIMITS = {"quick": 1, "standard": 1, "deep": 1, "practice": 3}
# 面试过期规则：24 小时无活动自动收尾；创建后 30 分钟未作答视为放弃。
INTERVIEW_STALE_HOURS = 24
INTERVIEW_ABANDON_MINUTES = 30
# 分享链接有效期（天）。
SHARE_TTL_DAYS = 7
SKIP_FEEDBACK = {
    "strengths": [],
    "improvements": ["本题主动跳过，计 0 分"],
    "summary": "未作答（主动跳过）",
}
# 训练计划任务模板：按 7 天轮换，嵌入知识点名。
TRAINING_TASK_TEMPLATES = [
    "第 {day} 天：复习「{kp}」核心概念，用自己的话写 3 条要点",
    "第 {day} 天：完成一道「{kp}」专项练习题，并记录易错点",
    "第 {day} 天：整理「{kp}」常见面试追问与应对思路",
    "第 {day} 天：模拟作答一道「{kp}」面试题并录音复盘",
    "第 {day} 天：阅读「{kp}」相关资料，输出一份对比笔记",
    "第 {day} 天：把「{kp}」知识点讲给他人听，检验表达是否清晰",
    "第 {day} 天：复盘本周「{kp}」学习成果，制定下周巩固计划",
]
EN_TRAINING_TASK_TEMPLATES = [
    "Day {day}: Review the core concepts of “{kp}” and write three key points in your own words",
    "Day {day}: Complete one focused practice question on “{kp}” and note common mistakes",
    "Day {day}: List common interview follow-ups on “{kp}” and how you would answer them",
    "Day {day}: Record a mock answer to a “{kp}” question and review it",
    "Day {day}: Read reference material on “{kp}” and write a comparison note",
    "Day {day}: Explain “{kp}” to someone else and check whether it sounds clear",
    "Day {day}: Review this week's progress on “{kp}” and plan next week's reinforcement",
]


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _prewarm_tts(text: str, voice: str, rate: float) -> None:
    """创建面试后异步预合成首题，写入现有磁盘缓存；失败静默。"""
    try:
        if not text or not tts.is_configured():
            return
        tts.synthesize_cached(text, voice, rate)
    except Exception:
        pass


def _sanitize_fields(*values: str) -> list[str] | None:
    """敏感词检查：命中拦截词返回 None，命中脱敏词返回替换后的文本。"""
    sanitized: list[str] = []
    for value in values:
        checked = content_guard.check_text(value or "")
        if checked["blocked"]:
            return None
        sanitized.append(checked["masked_text"])
    return sanitized


def _sanitize_delivery(raw) -> dict | None:
    """表达力指标白名单与数值收敛，避免前端传入任意结构污染报告。"""
    if not isinstance(raw, dict):
        return None

    def number(key: str, low: int = 0, high: int = 100000) -> int | None:
        value = raw.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        return max(low, min(high, int(value)))

    pace = str(raw.get("pace") or "")
    structure = [
        str(item)[:20]
        for item in (raw.get("structure_keywords") or [])
        if isinstance(item, str) and item.strip()
    ][:10]
    payload = {
        "source": "speech",
        "duration_seconds": number("duration_seconds"),
        "speech_seconds": number("speech_seconds"),
        "pause_ms": number("pause_ms"),
        "pause_count": number("pause_count"),
        "chars": number("chars"),
        "chars_per_minute": number("chars_per_minute"),
        "filler_count": number("filler_count"),
        "filler_per_minute": number("filler_per_minute"),
        "repeat_count": number("repeat_count"),
        "pace": pace if pace in {"slow", "ok", "fast", "unknown"} else "unknown",
        "structure_keywords": structure,
    }
    if payload["duration_seconds"] is None or payload["duration_seconds"] < 2:
        return None
    return payload


def _normalize_settings(raw: dict | None) -> dict:
    """把前端提交的设置收敛到白名单选项，非法值回退默认值。"""
    source = raw if isinstance(raw, dict) else {}
    settings = dict(DEFAULT_SETTINGS)
    persona = str(source.get("persona") or "")
    if persona in {"warm_hr", "tech_lead", "stress", "global"}:
        settings["persona"] = persona
    voice = str(source.get("voice") or "")
    if voice in VOICE_PRESETS:
        settings["voice"] = voice
    try:
        rate = float(source.get("rate", settings["rate"]))
    except (TypeError, ValueError):
        rate = settings["rate"]
    settings["rate"] = rate if rate in RATE_OPTIONS else 1.0
    for key in ("subtitles", "dynamic_followup", "video_recording", "strict_timing", "speech_input", "dual_assessment", "panel"):
        if key in source:
            settings[key] = bool(source[key])
    for key, options in (
        ("prep_seconds", PREP_OPTIONS),
        ("answer_seconds", ANSWER_OPTIONS),
        ("followup_seconds", FOLLOWUP_OPTIONS),
    ):
        try:
            value = int(source.get(key, settings[key]))
        except (TypeError, ValueError):
            value = settings[key]
        settings[key] = value if value in options else DEFAULT_SETTINGS[key]
    pack_id = str(source.get("company_pack") or "").strip()[:64]
    settings["company_pack"] = pack_id if company_packs.get_pack(pack_id) else ""
    language = str(source.get("language") or "").strip().lower()
    settings["language"] = language if language in LANGUAGES else DEFAULT_SETTINGS["language"]
    # 英文 / 双语面试默认使用外企人设与英文音色；用户显式选择时以用户为准。
    if settings["language"] != "zh":
        if not str(source.get("persona") or ""):
            settings["persona"] = "global"
        if not str(source.get("voice") or ""):
            settings["voice"] = "female_en"
    return settings


def _settings_of(row) -> dict:
    if row is None or "settings_json" not in row.keys():
        return dict(DEFAULT_SETTINGS)
    stored = loads(row["settings_json"], {}) or {}
    merged = dict(DEFAULT_SETTINGS)
    if isinstance(stored, dict):
        merged.update({key: value for key, value in stored.items() if key in DEFAULT_SETTINGS})
    return merged


def _resolve_config(payload: CreateInterviewRequest) -> tuple[dict | None, object]:
    """解析模式 / 难度 / 题量 / 时长 / 设置，创建与预览共用同一套规则。"""
    mode = (payload.mode or "standard").strip()
    if mode in MODE_PRESETS:
        preset = MODE_PRESETS[mode]
        if mode == "practice":
            question_count = max(5, min(12, int(payload.question_count or preset["question_count"])))
            duration_minutes = int(payload.duration_minutes or preset["duration_minutes"])
            if duration_minutes not in (10, 20, 35):
                return None, error_response(
                    "INVALID_ARGUMENT", "专项练习时长仅支持 10 / 20 / 35 分钟", 422
                )
        else:
            question_count = preset["question_count"]
            if mode == "quick" and payload.question_count:
                question_count = max(
                    3, min(preset["question_count"], int(payload.question_count))
                )
            duration_minutes = preset["duration_minutes"]
    elif mode in LEGACY_MODES:
        if not 5 <= int(payload.question_count) <= 8:
            return None, error_response("INVALID_ARGUMENT", "question_count 需在 5–8 之间", 422)
        question_count = int(payload.question_count)
        duration_minutes = int(payload.duration_minutes or 20)
    else:
        return None, error_response(
            "INVALID_ARGUMENT", "mode 仅支持 quick / standard / deep / practice", 422
        )

    difficulty = (payload.difficulty or "adaptive").strip()
    if difficulty not in DIFFICULTIES:
        return None, error_response(
            "INVALID_ARGUMENT", "difficulty 仅支持 basic / mid / hard / adaptive", 422
        )

    settings_source = dict(payload.settings or {})
    payload_language = (payload.language or "").strip().lower()
    if payload_language in LANGUAGES:
        settings_source["language"] = payload_language
    settings = _normalize_settings(settings_source)
    return (
        {
            "mode": mode,
            "mode_label": MODE_PRESETS.get(mode, {}).get("label")
            or LEGACY_MODES.get(mode, mode),
            "question_count": question_count,
            "duration_minutes": duration_minutes,
            "difficulty": difficulty,
            "difficulty_label": DIFFICULTIES[difficulty],
            "settings": settings,
        },
        None,
    )


def _plan_questions(
    resume_row, payload: CreateInterviewRequest, config: dict, rewrite: bool,
    user_id: int | None = None,
) -> tuple[list[dict], str, str]:
    """生成面试题目（预览不调用改写，创建时按原流程改写）。"""
    parsed = loads(resume_row["parsed_json"], {}) or {}
    resume_domain = (
        (resume_row["domain"] if "domain" in resume_row.keys() else None) or "it"
    )
    if (payload.job_title or "").strip() or (payload.jd_text or "").strip():
        domain = detect_domain(payload.job_title, payload.jd_text)
    else:
        domain = resume_domain
    focus_knowledge = (payload.focus_knowledge or "").strip()[:80]
    pack = company_packs.get_pack((config.get("settings") or {}).get("company_pack"))
    language = (config.get("settings") or {}).get("language") or "zh"
    if rewrite:
        questions, engine = interviewer.generate_questions(
            parsed,
            payload.jd_text,
            config["question_count"],
            domain=domain,
            mode=config["mode"],
            difficulty=config["difficulty"],
            focus_knowledge=focus_knowledge,
            user_id=user_id,
            company_pack=pack,
            job_title=payload.job_title,
            language=language,
        )
    else:
        questions, engine = interviewer.preview_questions(
            parsed,
            payload.jd_text,
            config["question_count"],
            domain=domain,
            mode=config["mode"],
            difficulty=config["difficulty"],
            focus_knowledge=focus_knowledge,
            user_id=user_id,
            company_pack=pack,
            job_title=payload.job_title,
            language=language,
        )
    return questions, engine, domain


def _focus_summary(
    payload: CreateInterviewRequest, questions: list[dict]
) -> tuple[str | None, int]:
    """提取聚焦知识点与命中题数，并从题目字典上摘除内部 focus 标记。"""
    focus = ((payload.focus_knowledge or "").strip()[:80]) or None
    matched = sum(1 for question in questions if question.pop("focus", None))
    return focus, matched


def _coverage_matrix(
    plan_categories: list[str],
    questions: list[dict],
    followup_enabled: bool = True,
    language: str = "zh",
) -> list[dict]:
    """按类别计划与六维实际分布生成考察矩阵。"""
    targets: dict[str, int] = {}
    for category in plan_categories:
        dimension = interviewer.CATEGORY_TO_DIMENSION.get(category)
        if dimension:
            targets[dimension] = targets.get(dimension, 0) + 1

    actual: dict[str, int] = {}
    followups = 0
    for question in questions:
        dimension = interviewer.question_dimension(question)
        actual[dimension] = actual.get(dimension, 0) + 1
        if question.get("follow_up_text") or question.get("follow_up"):
            followups += 1

    if followup_enabled:
        targets["adaptability"] = max(targets.get("adaptability", 0), 1)
    actual["adaptability"] = followups

    labels = interviewer.report_dimension_names(language)
    is_en = interviewer._language_is_en(language)
    rows = []
    for key, label in DIMENSIONS:
        target = targets.get(key, 0)
        count = actual.get(key, 0)
        planned = followup_enabled if key == "adaptability" else count >= target
        rows.append(
            {
                "key": key,
                "label": labels.get(key, label),
                "target": target,
                "actual": count,
                "covered": bool(planned),
                "source": ("Follow-up" if is_en else "追问")
                if key == "adaptability"
                else ("Questions" if is_en else "题目"),
            }
        )
    return rows


def _donor_index(questions: list[dict], actual: dict[str, int], targets: dict[str, int]):
    """找一道超额覆盖的题作为被替换对象，优先靠后且非介绍/动机题。"""
    for index in range(len(questions) - 1, -1, -1):
        category = questions[index].get("category") or ""
        dimension = interviewer.question_dimension(questions[index])
        if category in ("self_intro", "motivation"):
            continue
        if actual.get(dimension, 0) > targets.get(dimension, 0):
            return index
    return None


def _ensure_coverage(
    questions: list[dict],
    plan_categories: list[str],
    domain: str,
    user_id: int,
    parsed: dict,
    followup_enabled: bool,
    language: str = "zh",
) -> tuple[list[dict], list[str], bool]:
    """覆盖校验：缺维度时用同方向题库替换超额题，记录补题结果。"""
    targets: dict[str, int] = {}
    for category in plan_categories:
        dimension = interviewer.CATEGORY_TO_DIMENSION.get(category)
        if dimension:
            targets[dimension] = targets.get(dimension, 0) + 1

    filled: list[str] = []
    actual: dict[str, int] = {}
    for question in questions:
        dimension = interviewer.question_dimension(question)
        actual[dimension] = actual.get(dimension, 0) + 1

    for dimension, need in targets.items():
        while actual.get(dimension, 0) < need:
            donor = _donor_index(questions, actual, targets)
            used = {question.get("id") for question in questions}
            replacement = (
                question_bank.pick_dimension_replacement(
                    domain, dimension, used, parsed=parsed, user_id=user_id
                )
                if donor is not None
                else None
            )
            if replacement is None or donor is None:
                break
            old_dimension = interviewer.question_dimension(questions[donor])
            actual[old_dimension] = max(0, actual.get(old_dimension, 0) - 1)
            replacement["focus"] = False
            questions[donor] = replacement
            actual[dimension] = actual.get(dimension, 0) + 1
            filled.append(dimension)

    rows = _coverage_matrix(plan_categories, questions, followup_enabled, language)
    ok = all(row["covered"] for row in rows if row["key"] != "adaptability")
    return rows, filled, ok


def _format_distribution(questions: list[dict], language: str = "zh") -> list[dict]:
    categories: dict[str, int] = {}
    for question in questions:
        key = question.get("category") or "technical"
        categories[key] = categories.get(key, 0) + 1
    return [
        {
            "key": key,
            "label": interviewer.category_label(key, language),
            "count": count,
        }
        for key, count in sorted(categories.items(), key=lambda item: -item[1])
    ]


def _format_dimension_distribution(questions: list[dict], language: str = "zh") -> list[dict]:
    counts: dict[str, int] = {}
    for question in questions:
        key = interviewer.question_dimension(question)
        counts[key] = counts.get(key, 0) + 1
    labels = interviewer.report_dimension_names(language)
    return [
        {
            "key": key,
            "label": labels.get(key, name),
            "count": counts.get(key, 0),
        }
        for key, name in DIMENSIONS
    ]


def _feedback_dict(row) -> dict | None:
    """读取题目反馈，并为改进建议补充作答原文证据（improvement_items）。"""
    feedback = loads(row["feedback_json"], None)
    if not isinstance(feedback, dict):
        return feedback
    improvements = feedback.get("improvements")
    if isinstance(improvements, list):
        feedback["improvement_items"] = coach.attach_improvement_evidence(
            improvements, row["answer_text"] or ""
        )
    return feedback


def _retake_history(row, include_answer: bool = False) -> list[dict]:
    """重录历史：报告默认脱敏，只保留分数/反馈；本人题目接口可带原文。"""
    keys = row.keys()
    if "retake_history_json" not in keys:
        return []
    raw = loads(row["retake_history_json"], [])
    if not isinstance(raw, list):
        return []
    items = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            continue
        items.append(
            {
                "attempt": int(item.get("attempt") or index + 1),
                "answer_score": item.get("answer_score"),
                "started_at": item.get("started_at"),
                "retaken_at": item.get("retaken_at"),
                "feedback": item.get("feedback") if isinstance(item.get("feedback"), dict) else {},
                "answer_text": (item.get("answer_text") or "") if include_answer else None,
            }
        )
    return items


def _report_question_items(
    question_rows, recording_durations: dict[int, int] | None = None, language: str = "zh"
) -> list[dict]:
    """报告逐题反馈（脱敏版）：不含作答原文与追问内容，改进建议附证据片段。"""
    recording_durations = recording_durations or {}
    items = []
    for row in question_rows:
        feedback = loads(row["feedback_json"], None)
        if not isinstance(feedback, dict):
            feedback = {}
        improvements = [
            str(tip).strip()
            for tip in (feedback.get("improvements") or [])
            if str(tip).strip()
        ]
        duration_ms = int(recording_durations.get(int(row["idx"]), 0) or 0) * 1000
        items.append(
            {
                "idx": row["idx"],
                "text": interviewer.clean_question_text(row["text"]),
                "category": row["category"],
                "category_label": interviewer.category_label(row["category"], language),
                "dimension": row["dimension"],
                "dimension_label": interviewer.dimension_label(row["dimension"], language),
                "difficulty": row["difficulty"],
                "score": row["answer_score"],
                "skipped": bool(row["skipped"]),
                "code_score": (feedback.get("code") or {}).get("score"),
                "oral_score": feedback.get("oral_score"),
                "recording_duration_ms": duration_ms or None,
                "strengths": [
                    str(text) for text in (feedback.get("strengths") or []) if str(text).strip()
                ],
                "improvements": improvements,
                "improvement_items": coach.attach_improvement_evidence(
                    improvements, row["answer_text"] or "", duration_ms
                ),
                "retake_history": _retake_history(row, include_answer=False),
            }
        )
    return items


def _question_dict(row, language: str = "zh") -> dict:
    keys = row.keys()
    follow_up = None
    if row["follow_up_text"]:
        follow_up = {
            "text": interviewer.clean_question_text(row["follow_up_text"]),
            "dimension": row["dimension"],
            "answer": row["follow_up_answer"],
            "score": row["follow_up_score"],
            "gap": (row["follow_up_gap"] if "follow_up_gap" in keys else "") or "",
            "gap_label": interviewer.GAP_LABELS.get(
                row["follow_up_gap"] if "follow_up_gap" in keys else "", ""
            ),
        }
    follow_up2 = None
    if "follow_up2_text" in keys and row["follow_up2_text"]:
        follow_up2 = {
            "text": interviewer.clean_question_text(row["follow_up2_text"]),
            "dimension": row["dimension"],
            "answer": row["follow_up2_answer"],
            "score": row["follow_up2_score"],
            "gap": (row["follow_up2_gap"] if "follow_up2_gap" in keys else "") or "",
            "gap_label": interviewer.GAP_LABELS.get(
                row["follow_up2_gap"] if "follow_up2_gap" in keys else "", ""
            ),
        }
    return {
        "idx": row["idx"],
        "text": interviewer.clean_question_text(row["text"]),
        "category": row["category"],
        "category_label": interviewer.category_label(row["category"], language),
        "dimension": row["dimension"],
        "dimension_label": interviewer.dimension_label(row["dimension"], language),
        "difficulty": row["difficulty"],
        "hint": row["hint"],
        "skill_tags": loads(row["skill_tags"], []) or [],
        "domain": (row["domain"] if "domain" in row.keys() else None) or "it",
        "answer_text": row["answer_text"],
        "code_text": (row["code_text"] if "code_text" in keys else None) or "",
        "answer_score": row["answer_score"],
        "skipped": bool(row["skipped"]) if "skipped" in keys else False,
        "retake_count": (row["retake_count"] if "retake_count" in keys else 0) or 0,
        "retake_history": _retake_history(row, include_answer=True),
        "feedback": _feedback_dict(row),
        "follow_up": follow_up,
        "follow_up_score": row["follow_up_score"],
        "follow_up2": follow_up2,
        "engine": row["engine"],
        "started_at": row["started_at"] if "started_at" in keys else None,
    }


def _public_question(row, language: str = "zh") -> dict:
    keys = row.keys()
    return {
        "idx": row["idx"],
        "text": interviewer.clean_question_text(row["text"]),
        "category": row["category"],
        "category_label": interviewer.category_label(row["category"], language),
        "dimension": row["dimension"],
        "dimension_label": interviewer.dimension_label(row["dimension"], language),
        "difficulty": row["difficulty"],
        "hint": row["hint"],
        "domain": (row["domain"] if "domain" in keys else None) or "it",
        "started_at": row["started_at"] if "started_at" in keys else None,
    }


def _interview_dict(row) -> dict:
    keys = row.keys()
    return {
        "id": row["id"],
        "interview_id": row["id"],
        "resume_id": row["resume_id"],
        "job_title": row["job_title"],
        "jd_text": row["jd_text"],
        "mode": row["mode"],
        "mode_label": MODE_PRESETS.get(row["mode"], {}).get("label")
        or LEGACY_MODES.get(row["mode"], row["mode"]),
        "difficulty": (row["difficulty"] if "difficulty" in keys else None) or "adaptive",
        "duration_minutes": (row["duration_minutes"] if "duration_minutes" in keys else None) or 20,
        "prep_seconds": (row["prep_seconds"] if "prep_seconds" in keys else None) or PREP_SECONDS,
        "answer_seconds": (row["answer_seconds"] if "answer_seconds" in keys else None) or ANSWER_SECONDS,
        "followup_seconds": (row["followup_seconds"] if "followup_seconds" in keys else None)
        or FOLLOWUP_SECONDS,
        "status": row["status"],
        "question_total": row["question_total"],
        "current_index": row["current_index"],
        "engine": row["engine"],
        "created_at": row["created_at"],
        "finished_at": row["finished_at"],
        "settings": _settings_of(row),
        "language": _language_of(row),
        "language_label": LANGUAGES.get(_language_of(row), "中文"),
        "domain": (row["domain"] if "domain" in keys else None) or "it",
    }


def _answered_count(questions) -> int:
    return sum(1 for question in questions if question["answer_score"] is not None)


def _env_event_counts(interview) -> dict[str, int]:
    keys = interview.keys() if interview is not None else ()
    if interview is None or "env_events_json" not in keys:
        return {}
    events = loads(interview["env_events_json"], []) or []
    counts: dict[str, int] = {}
    for event in events:
        if isinstance(event, dict) and event.get("type"):
            key = str(event["type"])
            counts[key] = counts.get(key, 0) + 1
    return counts


def _difficulty_changes(interview) -> list[dict]:
    keys = interview.keys() if interview is not None else ()
    if interview is None or "difficulty_changes_json" not in keys:
        return []
    return loads(interview["difficulty_changes_json"], []) or []


def _parse_ts(value) -> datetime | None:
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def _last_active_of(interview) -> datetime | None:
    """最后活动时间：无记录时回退创建时间。"""
    keys = interview.keys() if interview is not None else ()
    raw = (interview["last_active_at"] if "last_active_at" in keys else None) or (
        interview["created_at"] if interview is not None else None
    )
    return _parse_ts(raw)


def _has_any_answer(question_rows) -> bool:
    return any((row["answer_text"] or "").strip() for row in question_rows)


def _touch_active(conn, interview_id: int) -> None:
    conn.execute(
        "UPDATE interviews SET last_active_at = ? WHERE id = ?",
        (_now(), interview_id),
    )


def _queue_expired_report(conn, interview):
    """为过期面试建一条占位报告，返回待后台生成的 (面试 id, 报告 id, 用户 id)。

    读接口里绝不能直接调 LLM：一次 25 秒超时，用户看到的就是页面卡死。
    这里只写占位行，正文交给 report_worker 在事务提交后异步生成。
    """
    cursor = conn.execute(
        "INSERT INTO reports (interview_id, total_score, dimension_scores_json, "
        "strengths_json, weaknesses_json, suggestions_json, hire_verdict, "
        "engine, created_at, version, is_current, extra_json, status) "
        "VALUES (?, 0, '{}', '[]', '[]', '[]', '', '', ?, 1, 1, '{}', 'generating')",
        (interview["id"], _now()),
    )
    return (int(interview["id"]), int(cursor.lastrowid), int(interview["user_id"]))


def _mark_expired(conn, interview, question_rows, with_report: bool, pending_out=None) -> None:
    """过期收尾：按已答题补报告（异步）并置 expired。

    pending_out 有值时只写占位行并登记，调用方在事务提交后再启动后台线程；
    为 None 时保留同步生成（只给写路径的极端情况用）。
    """
    if with_report:
        existing = conn.execute(
            "SELECT 1 FROM reports WHERE interview_id = ? LIMIT 1", (interview["id"],)
        ).fetchone()
        if not existing:
            if pending_out is not None:
                pending_out.append(_queue_expired_report(conn, interview))
            else:
                # 读路径里生成报告失败不能把整个 GET 变成 500；记录日志后仍标记过期，
                # 后续可手动重新生成。
                try:
                    _generate_report(conn, interview, question_rows)
                except Exception:
                    logger.exception(
                        "expired_report_generation_failed interview=%s", interview["id"]
                    )
    conn.execute(
        "UPDATE interviews SET status = 'expired', finished_at = ? WHERE id = ?",
        (_now(), interview["id"]),
    )


def _expire_if_stale(
    conn, interview, question_rows, generate_report: bool = True, pending_out=None
) -> bool:
    """惰性过期判定：命中则置 expired 并返回 True。供写路径复用。"""
    if interview["status"] != "ongoing":
        return False
    now = datetime.now()
    created = _parse_ts(interview["created_at"])
    last_active = _last_active_of(interview) or created
    has_answer = _has_any_answer(question_rows)
    if (
        not has_answer
        and interview["current_index"] == 1
        and created is not None
        and now - created > timedelta(minutes=INTERVIEW_ABANDON_MINUTES)
    ):
        _mark_expired(conn, interview, question_rows, with_report=False)
        return True
    if last_active is not None and now - last_active > timedelta(
        hours=INTERVIEW_STALE_HOURS
    ):
        _mark_expired(
            conn,
            interview,
            question_rows,
            with_report=has_answer and generate_report,
            pending_out=pending_out,
        )
        return True
    return False


def _sweep_expired(
    conn, user_id: int | None = None, generate_reports: bool = True, pending_out=None
) -> None:
    """惰性扫描进行中面试：超时未活动或放弃未开始的置 expired。

    列表接口只做状态收敛，不生成报告：避免一次列表请求串行调用多次 LLM
    并长时间占用事务。传 pending_out 时改为登记占位报告，交给调用方异步生成。
    """
    if user_id is None:
        rows = conn.execute(
            "SELECT * FROM interviews WHERE status = 'ongoing'"
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM interviews WHERE status = 'ongoing' AND user_id = ?",
            (user_id,),
        ).fetchall()
    for row in rows:
        question_rows = conn.execute(
            "SELECT * FROM questions WHERE interview_id = ? ORDER BY idx", (row["id"],)
        ).fetchall()
        _expire_if_stale(
            conn,
            row,
            question_rows,
            generate_report=generate_reports,
            pending_out=pending_out,
        )


def _generate_report(conn, interview, question_rows) -> None:
    """按已答题生成首版报告：finish 与过期收尾共用。"""
    language = _language_of(interview)
    questions = [_question_dict(item, language) for item in question_rows]
    report = interviewer.build_report(dict(interview), questions, language=language)
    extra = _report_extra(conn, interview, questions, report["dimension_scores"])
    report["extra"].update(extra)
    _ensure_training_plans(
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
    conn.execute(
        "INSERT INTO reports (interview_id, total_score, dimension_scores_json, "
        "strengths_json, weaknesses_json, suggestions_json, hire_verdict, engine, "
        "created_at, version, is_current, extra_json) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 1, ?)",
        (
            interview["id"],
            report["total_score"],
            dumps(report["dimension_scores"]),
            dumps(report["strengths"]),
            dumps(report["weaknesses"]),
            dumps(report["suggestions"]),
            report["hire_verdict"],
            report["engine"],
            _now(),
            dumps(report["extra"]),
        ),
    )

    # 轨迹：评分汇总与复盘教练。
    engine_name, model_name = agent_trace.engine_meta(report.get("engine"))
    dimension_text = "、".join(
        f"{QUESTION_DIMENSION_LABELS.get(key, key)} {value}"
        for key, value in (report.get("dimension_scores") or {}).items()
    )
    agent_trace.add(
        conn,
        interview["id"],
        "评分",
        "report_scoring",
        f"汇总 {len(questions)} 题，总分 {report['total_score']}；{dimension_text}。",
        engine=engine_name,
        model=model_name,
        tool_name="report_aggregator",
        hits=len(questions),
        fallback_reason="" if (engine_name or "").lower() in ("llm", "local-ft") else "规则引擎汇总",
    )
    agent_trace.add(
        conn,
        interview["id"],
        "复盘教练",
        "coach_report",
        f"生成 {len(report.get('suggestions') or [])} 条建议与训练计划，覆盖 {len((report.get('extra') or {}).get('knowledge_points') or [])} 个知识点。",
        engine="rule",
        model="规则引擎",
        tool_name="coach",
    )


def _training_plan_groups(conn, interview_id: int) -> list[dict]:
    """按知识点分组返回训练计划（保持生成时的薄弱优先顺序）。"""
    rows = conn.execute(
        f"SELECT *, {DUE_CLAUSE} AS is_due FROM training_plans "
        "WHERE interview_id = ? ORDER BY id",
        (interview_id,),
    ).fetchall()
    groups: dict[str, list[dict]] = {}
    for row in rows:
        groups.setdefault(row["knowledge_point"], []).append(
            {
                "id": row["id"],
                "day_index": row["day_index"],
                "task_text": row["task_text"],
                "status": row["status"],
                "done_at": row["done_at"],
                "is_due": bool(row["is_due"]),
            }
        )
    return [
        {"knowledge_point": name, "days": tasks} for name, tasks in groups.items()
    ]


def _report_dict(
    row, answered_count: int, question_total: int, interview=None, conn=None
) -> dict:
    payload = {
        "id": row["id"],
        "interview_id": row["interview_id"],
        "total_score": row["total_score"],
        "dimension_scores": loads(row["dimension_scores_json"], {}) or {},
        "strengths": loads(row["strengths_json"], []) or [],
        "weaknesses": loads(row["weaknesses_json"], []) or [],
        "suggestions": loads(row["suggestions_json"], []) or [],
        "hire_verdict": row["hire_verdict"],
        "answered_count": answered_count,
        "question_total": question_total,
        "engine": row["engine"],
        "created_at": row["created_at"],
        "version": (row["version"] if "version" in row.keys() else 1) or 1,
        "is_current": bool(row["is_current"] if "is_current" in row.keys() else 1),
        "extra": loads(row["extra_json"], {}) if "extra_json" in row.keys() else {},
        "difficulty_changes": _difficulty_changes(interview),
        "env_events": _env_event_counts(interview),
        "language": _language_of(interview) if interview is not None else "zh",
        "training_plan": [],
    }
    if conn is not None and interview is not None:
        payload["training_plan"] = _training_plan_groups(conn, interview["id"])
    return payload


def _decorate_report(conn, row, interview, question_rows) -> dict:
    """补齐六维、岗位匹配、知识点、参考答案、反馈与重新生成资格。"""
    language = _language_of(interview)
    questions = [_question_dict(item, language) for item in question_rows]
    payload = _report_dict(
        row,
        _answered_count(question_rows),
        interview["question_total"],
        interview=interview,
        conn=conn,
    )
    engine_model = agent_trace.engine_meta(payload.get("engine"))[1]
    if interviewer._language_is_en(language) and engine_model == "规则引擎":
        engine_model = "Rules engine"
    payload["engine_model"] = engine_model
    blueprint = loads(interview["blueprint_json"], {}) or {}
    plan_categories = blueprint.get("plan_categories") or question_bank.plan_for(len(questions))
    payload["coverage"] = _coverage_matrix(
        plan_categories,
        questions,
        bool(_settings_of(interview).get("dynamic_followup", True)),
        language,
    )
    payload["coverage_ok"] = all(
        row["covered"] for row in payload["coverage"] if row["key"] != "adaptability"
    )
    extra = payload.get("extra") or {}
    missing_dims = [
        key for key, _name in DIMENSIONS if key not in payload["dimension_scores"]
    ]
    resume_row = conn.execute(
        "SELECT * FROM resumes WHERE id = ?", (interview["resume_id"],)
    ).fetchone()
    parsed = (loads(resume_row["parsed_json"], {}) if resume_row else {}) or {}
    domain = (interview["domain"] if "domain" in interview.keys() else None) or "it"

    # 历史报告只有五维或缺少扩展信息时，按现有题目即时补算，保证雷达图六维完整。
    if missing_dims or not extra.get("job_match"):
        recomputed = interviewer.build_report(
            dict(interview), questions, language=language, use_llm=False
        )
        if missing_dims:
            payload["dimension_scores"] = recomputed["dimension_scores"]
            payload["strengths"] = recomputed["strengths"]
            payload["weaknesses"] = recomputed["weaknesses"]
            payload["suggestions"] = recomputed["suggestions"]
        base_extra = extra or recomputed["extra"]
        base_extra.update(
            coach.build_extra(
                parsed,
                interview["jd_text"] or "",
                questions,
                payload["dimension_scores"],
                language,
            )
        )
        base_extra["error_patterns"] = _error_patterns(questions, language)
        payload["extra"] = base_extra

    extra = payload["extra"] or {}
    payload["dimension_labels"] = extra.get("dimension_labels") or (
        interviewer.report_dimension_names(language)
    )
    payload["dimension_names"] = [
        payload["dimension_labels"].get(key, name) for key, name in DIMENSIONS
    ]
    payload["job_match"] = extra.get("job_match") or {}
    payload["knowledge_points"] = extra.get("knowledge_points") or []
    payload["error_patterns"] = extra.get("error_patterns") or []
    payload["dual_assessment"] = extra.get("dual_assessment") or {
        "enabled": False,
        "items": [],
    }
    payload["delivery"] = _delivery_summary(questions)
    recording_rows = conn.execute(
        "SELECT question_index, duration FROM recordings WHERE interview_id = ?",
        (interview["id"],),
    ).fetchall()
    recording_durations = {
        int(item["question_index"]): int(item["duration"] or 0)
        for item in recording_rows
    }
    payload["questions"] = _report_question_items(question_rows, recording_durations, language)
    payload["references"] = {
        str(question["idx"]): coach.build_reference(question, domain, language)
        for question in questions
    }
    # 决策轨迹的角色与摘要由规则引擎生成中文，英文报告不混排，直接不展示。
    payload["agent_trace"] = (
        []
        if interviewer._language_is_en(language)
        else agent_trace.list_for_interview(conn, interview["id"])
    )

    # 报告模块开关：缺失字段默认全开，关闭后不输出对应模块。
    modules = {
        **interviewer.DEFAULT_REPORT_MODULES,
        **(extra.get("modules") or {}),
    }
    payload["modules"] = modules
    if not modules.get("questions", True):
        payload["questions"] = []
        payload["references"] = {}
    if not modules.get("knowledge_points", True):
        payload["knowledge_points"] = []
    if not modules.get("suggestions", True):
        payload["suggestions"] = []

    feedback_rows = conn.execute(
        "SELECT * FROM report_feedback WHERE interview_id = ? ORDER BY id DESC",
        (interview["id"],),
    ).fetchall()
    payload["feedback"] = [
        {
            "id": item["id"],
            "rating": item["rating"],
            "categories": loads(item["categories_json"], []),
            "message": item["message"],
            "satisfaction": (
                item["satisfaction"] if "satisfaction" in item.keys() else None
            ),
            "created_at": item["created_at"],
        }
        for item in feedback_rows
    ]

    version_rows = conn.execute(
        "SELECT version FROM reports WHERE interview_id = ?", (interview["id"],)
    ).fetchall()
    versions = [int(item["version"] or 1) for item in version_rows]
    max_version = max(versions or [1])
    regenerated = any(value > 1 for value in versions)
    try:
        age_days = (datetime.now() - datetime.fromisoformat(row["created_at"])).days
    except (TypeError, ValueError):
        age_days = 999
    allowed = not regenerated and age_days <= 7
    reason = (
        ""
        if allowed
        else ("已使用过一次重新生成" if regenerated else "超过 7 天，无法重新生成")
    )
    payload["regenerate"] = {
        "allowed": allowed,
        "reason": reason,
        "next_version": max_version + 1,
    }
    return payload


def _error_patterns(questions: list[dict], language: str = "zh") -> list[dict]:
    """按追问缺口聚合错误模式，并附一条对应作答原话。"""
    buckets: dict[str, dict] = {}
    for question in questions:
        for key in ("follow_up", "follow_up2"):
            item = question.get(key) or {}
            gap = (item.get("gap") or "").strip()
            if not gap:
                continue
            label = interviewer.gap_detail(gap, language).get("gap_label") or gap
            entry = buckets.setdefault(
                label, {"name": label, "gap": gap, "count": 0, "quote": ""}
            )
            entry["count"] += 1
            if not entry["quote"]:
                text = str(question.get("answer_text") or "").strip()
                if text and text != TIMEOUT_ANSWER:
                    entry["quote"] = re.sub(r"\s+", " ", text)[:80]
    return sorted(buckets.values(), key=lambda item: -item["count"])


def _delivery_summary(questions: list[dict]) -> dict | None:
    """聚合语音作答的表达力指标；没有语音数据时返回 None。"""
    items = []
    for question in questions:
        feedback = question.get("feedback")
        if not isinstance(feedback, dict):
            continue
        delivery = feedback.get("delivery")
        if isinstance(delivery, dict):
            items.append(delivery)
    if not items:
        return None

    def values(key: str) -> list[float]:
        return [
            float(item[key])
            for item in items
            if isinstance(item.get(key), (int, float)) and not isinstance(item.get(key), bool)
        ]

    rates = values("chars_per_minute")
    fillers = values("filler_per_minute")
    pauses = values("pause_ms")
    pace_counts = {"slow": 0, "ok": 0, "fast": 0, "unknown": 0}
    for item in items:
        pace = item.get("pace")
        pace_counts[pace if pace in pace_counts else "unknown"] += 1

    avg_rate = round(sum(rates) / len(rates)) if rates else None
    avg_filler = round(sum(fillers) / len(fillers), 1) if fillers else None
    pause_seconds = round(sum(pauses) / 1000) if pauses else 0
    tips: list[str] = []
    if avg_rate is not None and avg_rate > 320:
        tips.append("语速偏快，重点句后停半秒，让面试官跟上你的思路。")
    elif avg_rate is not None and avg_rate < 180:
        tips.append("语速偏慢，先把结论说出来，再补背景和细节。")
    if avg_filler is not None and avg_filler >= 4:
        tips.append("口头语偏多，回答前先想好第一句，减少“嗯、那个”。")
    if pause_seconds >= 10:
        tips.append("停顿偏多，可以用“第一、第二、最后”串起回答结构。")
    if not tips:
        tips.append("表达节奏整体稳定，继续保持结论先行、再补证据。")
    return {
        "sample_count": len(items),
        "avg_chars_per_minute": avg_rate,
        "avg_filler_per_minute": avg_filler,
        "total_pause_seconds": pause_seconds,
        "pace_counts": pace_counts,
        "tips": tips[:3],
    }


def _dual_assessment(questions: list[dict]) -> dict:
    """技术双考核汇总：思路分、代码分与边界覆盖，供报告页展示。"""
    items = []
    oral_scores = []
    code_scores = []
    boundary_hits = 0
    for question in questions:
        feedback = question.get("feedback") or {}
        code_feedback = feedback.get("code") or {}
        if not code_feedback:
            continue
        oral = feedback.get("oral_score")
        code = code_feedback.get("score")
        metrics = code_feedback.get("metrics") or {}
        if isinstance(oral, (int, float)):
            oral_scores.append(float(oral))
        if isinstance(code, (int, float)):
            code_scores.append(float(code))
        if metrics.get("has_boundary"):
            boundary_hits += 1
        items.append(
            {
                "idx": question.get("idx"),
                "oral_score": oral,
                "code_score": code,
                "has_code": bool(code_feedback.get("has_code")),
                "has_boundary": bool(metrics.get("has_boundary")),
            }
        )
    if not items:
        return {"enabled": False, "items": []}
    return {
        "enabled": True,
        "oral_avg": int(sum(oral_scores) / len(oral_scores) + 0.5) if oral_scores else None,
        "code_avg": int(sum(code_scores) / len(code_scores) + 0.5) if code_scores else None,
        "boundary_hits": boundary_hits,
        "items": items,
    }


def _report_extra(conn, interview, questions, dimension_scores) -> dict:
    resume_row = conn.execute(
        "SELECT * FROM resumes WHERE id = ?", (interview["resume_id"],)
    ).fetchone()
    parsed = (loads(resume_row["parsed_json"], {}) if resume_row else {}) or {}
    extra = coach.build_extra(
        parsed,
        interview["jd_text"] or "",
        questions,
        dimension_scores,
        _language_of(interview),
    )
    extra["error_patterns"] = _error_patterns(questions, _language_of(interview))
    extra["dual_assessment"] = _dual_assessment(questions)
    return extra


def _duplicate_interview_response(conn, row) -> dict:
    """幂等命中：按既有会话还原与创建成功一致的响应结构。"""
    data = _interview_dict(row)
    question_rows = conn.execute(
        "SELECT * FROM questions WHERE interview_id = ? ORDER BY idx", (row["id"],)
    ).fetchall()
    current = None
    if row["status"] == "ongoing":
        current = next(
            (item for item in question_rows if item["idx"] == row["current_index"]), None
        )
        if current is None or current["answer_score"] is not None:
            current = next(
                (item for item in question_rows if item["answer_score"] is None), None
            )
    data["difficulty_label"] = DIFFICULTIES.get(data["difficulty"], "自适应")
    data["blueprint"] = loads(row["blueprint_json"], {}) or {}
    data["domain_label"] = domain_label(data["domain"])
    data["current_question"] = _public_question(current, _language_of(row)) if current else None
    data["duplicated"] = True
    return data


@router.post("")
def create_interview(
    payload: CreateInterviewRequest, user: dict = Depends(current_user)
):
    return _create_interview(payload, user, skip_limits=False)


@router.post("/{interview_id}/next-round")
def create_next_round(interview_id: int, user: dict = Depends(current_user)):
    """进入多轮面试的下一轮：沿用岗位、简历与设置，只切换轮次标签。"""
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM interviews WHERE id = ? AND user_id = ?",
            (interview_id, user["id"]),
        ).fetchone()
    if not row:
        return error_response("NOT_FOUND", "面试不存在", 404)
    settings = loads(row["settings_json"], {}) or {}
    plan = [str(item) for item in (settings.get("round_plan") or []) if str(item).strip()]
    index = int(settings.get("round_index") or 1)
    group = row["round_group"]
    if len(plan) <= 1 or not group:
        return error_response("INVALID_ARGUMENT", "当前面试不是多轮面试", 409)
    if index >= len(plan):
        return error_response("INVALID_ARGUMENT", "已经是最后一轮，没有下一轮", 409)
    payload = CreateInterviewRequest(
        resume_id=row["resume_id"],
        jd_text=row["jd_text"] or "",
        question_count=row["question_total"],
        mode=row["mode"],
        difficulty=row["difficulty"],
        duration_minutes=row["duration_minutes"],
        job_title=row["job_title"] or "",
        settings=dict(settings),
        confirm_notice=True,
        round_plan=plan,
    )
    return _create_interview(
        payload,
        user,
        skip_limits=True,
        round_group=group,
        round_index=index + 1,
    )


@router.get("/{interview_id}/rounds")
def round_summary(interview_id: int, user: dict = Depends(current_user)):
    """多轮面试汇总：按轮次列出得分与状态，供合并报告与“进入下一轮”使用。"""
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM interviews WHERE id = ? AND user_id = ?",
            (interview_id, user["id"]),
        ).fetchone()
        if not row:
            return error_response("NOT_FOUND", "面试不存在", 404)
        group = row["round_group"]
        if group:
            rows = conn.execute(
                "SELECT * FROM interviews WHERE user_id = ? AND round_group = ?",
                (user["id"], group),
            ).fetchall()
        else:
            rows = [row]
        items = []
        for item in rows:
            item_settings = loads(item["settings_json"], {}) or {}
            report = conn.execute(
                "SELECT total_score FROM reports WHERE interview_id = ? "
                "ORDER BY is_current DESC, id DESC LIMIT 1",
                (item["id"],),
            ).fetchone()
            items.append(
                {
                    "id": item["id"],
                    "round_index": int(item_settings.get("round_index") or 1),
                    "round_total": int(item_settings.get("round_total") or 1),
                    "round_label": item_settings.get("round_label") or "单轮面试",
                    "status": item["status"],
                    "total_score": report["total_score"] if report else None,
                    "created_at": item["created_at"],
                    "is_current": int(item["id"]) == int(interview_id),
                }
            )
    items.sort(key=lambda entry: entry["round_index"])
    scored = [entry["total_score"] for entry in items if entry["total_score"] is not None]
    return {
        "round_group": group,
        "items": items,
        "average": round(sum(scored) / len(scored), 1) if scored else None,
        "completed": sum(1 for entry in items if entry["status"] == "finished"),
        "total": len(items),
    }


def _create_interview(
    payload: CreateInterviewRequest,
    user: dict,
    skip_limits: bool = False,
    round_group: str | None = None,
    round_index: int = 1,
):
    started_perf = time.perf_counter()
    # 延后改写：本地抽题先返回，LLM 改写放到后台线程回填题面。
    rewrite_deferred = bool(payload.defer_rewrite)
    guarded = _sanitize_fields(
        payload.job_title, payload.jd_text, payload.focus_knowledge or ""
    )
    if guarded is None:
        return error_response(
            "CONTENT_BLOCKED", "提交内容包含敏感词，请修改后重试", 422
        )
    payload.job_title, payload.jd_text, payload.focus_knowledge = guarded

    config, error = _resolve_config(payload)
    if error is not None:
        return error

    with db_session() as conn:
        if not skip_limits and user.get("is_guest"):
            guest_limit = as_int(get_setting(conn, "guest_interview_limit"), 2)
            existing_count = conn.execute(
                "SELECT COUNT(*) FROM interviews WHERE user_id = ?", (user["id"],)
            ).fetchone()[0]
            if guest_limit > 0 and existing_count >= guest_limit:
                return error_response(
                    "GUEST_REGISTER_REQUIRED",
                    f"游客可体验 {guest_limit} 场面试，注册后可继续练习并保留记录",
                    409,
                )

        # 每日面试上限：由运营后台「系统参数」配置，0 表示不限制。
        daily_limit = as_int(get_setting(conn, "max_interviews_per_day"), 10)
        if not skip_limits and daily_limit > 0:
            cutoff_24h = (
                datetime.now() - timedelta(hours=24)
            ).isoformat(timespec="seconds")
            daily_count = conn.execute(
                "SELECT COUNT(*) FROM interviews WHERE user_id = ? AND created_at >= ?",
                (user["id"], cutoff_24h),
            ).fetchone()[0]
            if daily_count >= daily_limit:
                return error_response(
                    "DAILY_LIMIT_REACHED",
                    f"每日最多创建 {daily_limit} 场面试，请明日再试",
                    429,
                )

        client_token = (payload.client_token or "").strip()
        if client_token:
            existing = conn.execute(
                "SELECT * FROM interviews WHERE client_token = ? AND user_id = ? "
                "ORDER BY id DESC LIMIT 1",
                (client_token, user["id"]),
            ).fetchone()
            if existing:
                return _duplicate_interview_response(conn, existing)

        # 同岗位 24 小时创建限次：专项练习不计数也不受限。
        if not skip_limits and config["mode"] != "practice":
            cutoff = (
                datetime.now() - timedelta(hours=RATE_LIMIT_WINDOW_HOURS)
            ).isoformat(timespec="seconds")
            recent = conn.execute(
                "SELECT COUNT(*) AS c FROM interviews WHERE job_title = ? "
                "AND created_at >= ? AND mode != 'practice' AND user_id = ?",
                (payload.job_title, cutoff, user["id"]),
            ).fetchone()["c"]
            if recent >= INTERVIEW_RATE_LIMIT:
                return error_response(
                    "INTERVIEW_RATE_LIMITED",
                    "同岗位 24 小时内最多创建 3 次，请次日再练或选择专项练习",
                    409,
                )

        resume_row = conn.execute(
            "SELECT * FROM resumes WHERE id = ? AND user_id = ?",
            (payload.resume_id, user["id"]),
        ).fetchone()
        if not resume_row:
            return error_response("NOT_FOUND", "简历不存在", 404)

        parsed_resume = loads(resume_row["parsed_json"], {}) or {}
        settings = config["settings"]
        # 多轮面试：轮次信息写入 settings，round_group 落在 interviews 列上便于汇总。
        round_plan = [
            str(item).strip()[:32] for item in (payload.round_plan or []) if str(item).strip()
        ]
        round_label = ""
        round_group_id = None
        if len(round_plan) > 1:
            position = max(1, min(int(round_index or 1), len(round_plan)))
            settings["round_plan"] = round_plan
            settings["round_index"] = position
            settings["round_total"] = len(round_plan)
            settings["round_label"] = round_plan[position - 1]
            round_label = settings["round_label"]
            round_group_id = round_group or uuid.uuid4().hex
        # 跨场次记忆：游客不参与，避免一次性会话污染画像。
        memory_point = None
        memory_info = None
        if not user.get("is_guest") and not (payload.focus_knowledge or "").strip():
            memory_info = agent_trace.memory_snapshot(conn, user["id"])
            memory_point = memory_info["weak_point"] if memory_info else None
            if memory_point:
                payload.focus_knowledge = memory_point["name"]

    # 出题与覆盖校验可能调用 LLM，放到事务外，避免长时间占用数据库连接与行锁。
    questions, engine, domain = _plan_questions(
        resume_row, payload, config, not rewrite_deferred, user["id"]
    )
    if not questions:
        return error_response("INTERNAL_ERROR", "题目生成失败，请稍后重试", 500)
    if round_label:
        questions = _order_for_round(questions, round_label)
    plan_categories = question_bank.plan_for(len(questions))
    coverage_rows, coverage_filled, coverage_ok = _ensure_coverage(
        questions,
        plan_categories,
        domain,
        user["id"],
        parsed_resume,
        bool(settings.get("dynamic_followup", True)),
        settings.get("language") or "zh",
    )
    focus_knowledge, focus_matched = _focus_summary(payload, questions)
    # 覆盖校验可能替换成中文题，这里补翻成英文，保证整场语言一致。
    questions = interviewer.localize_missing(
        questions, settings.get("language") or "zh", domain
    )

    created_at = _now()
    # 题面改写延后：先把题库原文落库，后台线程拿到 LLM 结果后再回填，前端据 status 轮询。
    if rewrite_deferred:
        settings["rewrite_status"] = "pending"
    blueprint = {
        "mode": config["mode"],
        "mode_label": config["mode_label"],
        "difficulty": config["difficulty"],
        "difficulty_label": config["difficulty_label"],
        "question_count": len(questions),
        "duration_minutes": config["duration_minutes"],
        "prep_seconds": settings["prep_seconds"],
        "answer_seconds": settings["answer_seconds"],
        "followup_seconds": settings["followup_seconds"],
        "settings": settings,
        "language": settings.get("language") or "zh",
        "language_label": LANGUAGES.get(settings.get("language") or "zh", "中文"),
        "categories": _format_distribution(questions, settings.get("language") or "zh"),
        "dimensions": _format_dimension_distribution(
            questions, settings.get("language") or "zh"
        ),
        "scoring_dimensions": [
            {"key": key, "label": label}
            for key, label in interviewer.report_dimension_names(
                settings.get("language") or "zh"
            ).items()
        ],
        "notice_confirmed": bool(payload.confirm_notice),
        "focus_knowledge": focus_knowledge,
        "focus_matched": focus_matched,
        "plan_categories": plan_categories,
        "coverage": coverage_rows,
        "coverage_ok": coverage_ok,
        "coverage_filled": coverage_filled,
        "created_at": created_at,
    }
    with db_session() as conn:
        try:
            cursor = conn.execute(
                "INSERT INTO interviews (user_id, resume_id, job_title, jd_text, mode, "
                "difficulty, duration_minutes, prep_seconds, answer_seconds, "
                "followup_seconds, blueprint_json, settings_json, status, question_total, "
                "current_index, client_token, engine, created_at, domain, round_group) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ongoing', ?, 1, ?, ?, ?, ?, ?)",
                (
                    user["id"],
                    payload.resume_id,
                    payload.job_title,
                    payload.jd_text,
                    config["mode"],
                    config["difficulty"],
                    config["duration_minutes"],
                    settings["prep_seconds"],
                    settings["answer_seconds"],
                    settings["followup_seconds"],
                    dumps(blueprint),
                    dumps(settings),
                    len(questions),
                    client_token or None,
                    engine,
                    created_at,
                    domain,
                    round_group_id,
                ),
            )
        except IntegrityError:
            # 唯一索引兜底：并发重复提交时返回已创建的面试，保证幂等。
            if client_token:
                existing = conn.execute(
                    "SELECT * FROM interviews WHERE client_token = ? AND user_id = ? "
                    "ORDER BY id DESC LIMIT 1",
                    (client_token, user["id"]),
                ).fetchone()
                if existing:
                    return _duplicate_interview_response(conn, existing)
            raise
        interview_id = cursor.lastrowid
        for index, question in enumerate(questions, start=1):
            conn.execute(
                "INSERT INTO questions (interview_id, idx, text, category, dimension, "
                "difficulty, hint, skill_tags, bank_id, engine, domain, started_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    interview_id,
                    index,
                    question["text"],
                    question["category"],
                    question["dimension"],
                    question["difficulty"],
                    question["hint"],
                    dumps(question["skill_tags"]),
                    # 存抽题内部 id（题库条目是 10000+行号），跨场次轮换按这个口径比对；
                    # 老数据里存的是题库行号，而题库行又是静态题的副本，指同一道题，不影响降权。
                    question.get("id"),
                    engine,
                    domain,
                    created_at if index == 1 else None,
                ),
            )

        # 智能体决策轨迹：画像、匹配、记忆、规划与工具调用。
        skills = [str(item) for item in (parsed_resume.get("skills") or [])][:8]
        engine_name, model_name = agent_trace.engine_meta(engine)
        fallback_reason = (
            "" if (engine_name or "").lower() in ("llm", "local-ft") else "未启用 LLM 或调用失败，使用规则引擎兜底"
        )
        agent_trace.add(
            conn,
            interview_id,
            "简历画像",
            "resume_profile",
            f"识别技能 {len(skills)} 项：{'、'.join(skills) or '未识别'}；目标岗位「{payload.job_title or '未填写'}」。",
            engine="rule",
            model="规则引擎",
            tool_name="resume_parser",
            tool_query=payload.job_title or "",
        )
        pack = company_packs.get_pack(settings.get("company_pack"))
        agent_trace.add(
            conn,
            interview_id,
            "岗位匹配",
            "job_match",
            f"岗位方向 {domain_label(domain)}，公司包「{(pack or {}).get('name') or '无'}」，按岗位与技能标签匹配题目。",
            engine="rule",
            model="规则引擎",
            tool_name="job_matcher",
            tool_query=f"{payload.job_title} {(payload.jd_text or '')[:80]}".strip(),
        )
        if memory_point:
            pattern = (memory_info or {}).get("error_pattern") or {}
            pattern_text = (
                f"，上次卡点「{pattern['name']}」出现 {pattern.get('count', 0)} 次"
                if pattern.get("name")
                else ""
            )
            agent_trace.add(
                conn,
                interview_id,
                "记忆",
                "weak_point_memory",
                (
                    f"读取跨场记忆，最薄弱知识点「{memory_point['name']}」"
                    f"（掌握度 {memory_point.get('score')}）{pattern_text}，作为本场出题聚焦。"
                ),
                engine="rule",
                model="规则引擎",
                tool_name="user_agent_memory",
                tool_query=memory_point["name"],
                hits=1,
            )
        category_text = "、".join(
            f"{item['label']}×{item['count']}" for item in blueprint["categories"]
        )
        agent_trace.add(
            conn,
            interview_id,
            "面试规划",
            "question_plan",
            f"生成 {len(questions)} 题；类别分布：{category_text}；聚焦「{focus_knowledge or '无'}」，命中 {focus_matched} 题，覆盖 {sum(1 for row in coverage_rows if row['covered'])}/{len(coverage_rows)} 个维度。",
            engine=engine_name,
            model=model_name,
            tool_name="question_bank",
            tool_query=f"{payload.job_title} {'、'.join(skills[:5])}".strip(),
            hits=len(questions),
            fallback_reason=fallback_reason,
        )
        missing = [
            row["label"] for row in coverage_rows
            if not row["covered"] and row["key"] != "adaptability"
        ]
        agent_trace.add(
            conn,
            interview_id,
            "覆盖校验",
            "coverage_check",
            (
                f"考察矩阵覆盖 {sum(1 for row in coverage_rows if row['covered'])}/{len(coverage_rows)}；"
                + (f"补题 {len(coverage_filled)} 道（{'、'.join(coverage_filled)}）。" if coverage_filled else "无需补题。")
            ),
            engine="rule",
            model="规则引擎",
            tool_name="coverage_check",
            tool_query="、".join(row["label"] for row in coverage_rows),
            hits=sum(1 for row in coverage_rows if row["covered"]),
            fallback_reason=(f"未覆盖：{'、'.join(missing)}" if missing else ""),
        )

    analytics_service.record_event(
        user["id"],
        "interview_created",
        {"job_title": payload.job_title, "mode": config["mode"]},
        interview_id=interview_id,
    )

    # 事务已提交，题面可以被后台线程读到：立刻开始改写，用户此刻已经在准备倒计时里。
    if rewrite_deferred:
        question_worker.start_rewrite(interview_id, user["id"])
    logger.info(
        "interview_create_ms=%d interview=%s deferred=%s",
        int((time.perf_counter() - started_perf) * 1000),
        interview_id,
        rewrite_deferred,
    )

    # 首题预合成走后台线程，不阻塞创建响应；音色与语速沿用本场设置。
    if tts.is_configured() and questions:
        threading.Thread(
            target=_prewarm_tts,
            args=(
                questions[0]["text"],
                str(settings.get("voice") or "female_warm"),
                float(settings.get("rate") or 1.0),
            ),
            daemon=True,
        ).start()

    language = settings.get("language") or "zh"
    return {
        "interview_id": interview_id,
        "resume_id": payload.resume_id,
        "job_title": payload.job_title,
        "status": "ongoing",
        "mode": config["mode"],
        "mode_label": config["mode_label"],
        "difficulty": config["difficulty"],
        "difficulty_label": config["difficulty_label"],
        "duration_minutes": config["duration_minutes"],
        "prep_seconds": settings["prep_seconds"],
        "answer_seconds": settings["answer_seconds"],
        "followup_seconds": settings["followup_seconds"],
        "settings": settings,
        "language": language,
        "language_label": LANGUAGES.get(language, "中文"),
        "blueprint": blueprint,
        "question_total": len(questions),
        "current_index": 1,
        "engine": engine,
        "rewrite_status": settings.get("rewrite_status") or "ready",
        "domain": domain,
        "domain_label": domain_label(domain),
        "current_question": {
            "idx": 1,
            "text": questions[0]["text"],
            "category": questions[0]["category"],
            "category_label": interviewer.category_label(questions[0]["category"], language),
            "dimension": questions[0]["dimension"],
            "dimension_label": interviewer.dimension_label(questions[0]["dimension"], language),
            "difficulty": questions[0]["difficulty"],
            "hint": questions[0]["hint"],
            "domain": domain,
            "started_at": created_at,
        },
    }


@router.post("/preview")
def preview_interview(
    payload: CreateInterviewRequest, user: dict = Depends(current_user)
):
    """面试蓝图预览：不创建记录，确认后由前端再调用创建接口。"""
    config, error = _resolve_config(payload)
    if error is not None:
        return error

    with db_session() as conn:
        resume_row = conn.execute(
            "SELECT * FROM resumes WHERE id = ? AND user_id = ?",
            (payload.resume_id, user["id"]),
        ).fetchone()
        if not resume_row:
            return error_response("NOT_FOUND", "简历不存在", 404)
        questions, _engine, domain = _plan_questions(
            resume_row, payload, config, False, user["id"]
        )

    if not questions:
        return error_response("INTERNAL_ERROR", "题目规划失败，请稍后重试", 500)
    focus_knowledge, focus_matched = _focus_summary(payload, questions)

    settings = config["settings"]
    language = settings.get("language") or "zh"
    return {
        "blueprint": {
            "mode": config["mode"],
            "mode_label": config["mode_label"],
            "difficulty": config["difficulty"],
            "difficulty_label": config["difficulty_label"],
            "question_count": len(questions),
            "duration_minutes": config["duration_minutes"],
            "prep_seconds": settings["prep_seconds"],
            "answer_seconds": settings["answer_seconds"],
            "followup_seconds": settings["followup_seconds"],
            "categories": _format_distribution(questions, language),
            "dimensions": _format_dimension_distribution(questions, language),
            "scoring_dimensions": [
                {"key": key, "label": label}
                for key, label in interviewer.report_dimension_names(language).items()
            ],
            "settings": settings,
            "language": language,
            "language_label": LANGUAGES.get(language, "中文"),
            "focus_knowledge": focus_knowledge,
            "focus_matched": focus_matched,
        },
        "questions": [
            {
                "idx": index,
                "category": question["category"],
                "category_label": interviewer.category_label(question["category"], language),
                "dimension_label": interviewer.dimension_label(question["dimension"], language),
                "difficulty": question["difficulty"],
                "text": question["text"],
            }
            for index, question in enumerate(questions, start=1)
        ],
        "notice": NOTICE_ITEMS,
        "domain": domain,
        "domain_label": domain_label(domain),
    }


@router.get("")
def list_interviews(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    job_title: str = Query(""),
    status: str = Query(""),
    min_score: int | None = Query(None, ge=0, le=100),
    max_score: int | None = Query(None, ge=0, le=100),
    days: int = Query(0, ge=0, le=365),
    user: dict = Depends(current_user),
):
    """面试列表：支持岗位、状态、分数区间与最近天数筛选。"""
    where: list[str] = ["i.user_id = ?"]
    params: list[object] = [user["id"]]
    if job_title.strip():
        where.append("i.job_title LIKE ?")
        params.append(f"%{job_title.strip()}%")
    if status.strip() in ("ongoing", "finished", "expired"):
        where.append("i.status = ?")
        params.append(status.strip())
    if days:
        cutoff = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
        where.append("i.created_at >= ?")
        params.append(cutoff)
    # 分数筛选下沉到 SQL，避免先全量取数再在内存里过滤。
    if min_score is not None:
        where.append("r.total_score IS NOT NULL AND r.total_score >= ?")
        params.append(min_score)
    if max_score is not None:
        where.append("r.total_score IS NOT NULL AND r.total_score <= ?")
        params.append(max_score)
    where_sql = " AND ".join(where)

    with db_session() as conn:
        _sweep_expired(conn, user["id"], generate_reports=False)
        offset = (page - 1) * page_size
        base = (
            "FROM interviews i LEFT JOIN reports r ON r.id = ("
            "SELECT MAX(r2.id) FROM reports r2 "
            "WHERE r2.interview_id = i.id AND r2.is_current = 1) "
            f"WHERE {where_sql}"
        )
        total = int(
            conn.execute(f"SELECT COUNT(*) {base}", params).fetchone()[0]
        )
        rows = conn.execute(
            "SELECT i.*, r.id AS report_id, r.total_score AS total_score, "
            f"r.hire_verdict AS hire_verdict {base} "
            "ORDER BY i.created_at DESC, i.id DESC LIMIT ? OFFSET ?",
            (*params, page_size, offset),
        ).fetchall()
        # 已答题数：一次性按页内面试编号聚合，避免逐行查询（N+1）。
        answered: dict[int, int] = {}
        ids = [int(row["id"]) for row in rows]
        if ids:
            placeholders = ",".join("?" for _ in ids)
            for count_row in conn.execute(
                "SELECT interview_id, COUNT(*) AS cnt FROM questions "
                f"WHERE interview_id IN ({placeholders}) AND answer_score IS NOT NULL "
                "GROUP BY interview_id",
                ids,
            ).fetchall():
                answered[int(count_row["interview_id"])] = int(count_row["cnt"])

    items = []
    for row in rows:
        item = _interview_dict(row)
        item["answered_count"] = answered.get(int(row["id"]), 0)
        item["report_id"] = row["report_id"]
        item["total_score"] = row["total_score"]
        item["hire_verdict"] = row["hire_verdict"]
        items.append(item)

    return {
        "items": items,
        "page": page,
        "page_size": page_size,
        "total": total,
        "total_pages": (total + page_size - 1) // page_size,
    }


def _timing(row, current_row) -> dict:
    keys = row.keys()
    prep = int((row["prep_seconds"] if "prep_seconds" in keys else None) or PREP_SECONDS)
    answer_seconds = int(
        (row["answer_seconds"] if "answer_seconds" in keys else None) or ANSWER_SECONDS
    )
    followup = int(
        (row["followup_seconds"] if "followup_seconds" in keys else None) or FOLLOWUP_SECONDS
    )
    duration = int((row["duration_minutes"] if "duration_minutes" in keys else None) or 20)
    started_at = current_row["started_at"] if current_row is not None else None
    timing = {
        "prep_seconds": prep,
        "answer_seconds": answer_seconds,
        "followup_seconds": followup,
        "duration_minutes": duration,
        "started_at": started_at,
    }
    if not started_at:
        timing.update({"phase": "idle", "remaining_seconds": prep})
        return timing
    try:
        elapsed = int((datetime.now() - datetime.fromisoformat(started_at)).total_seconds())
    except ValueError:
        elapsed = 0
    elapsed = max(0, elapsed)
    if elapsed < prep:
        phase, remaining = "prep", prep - elapsed
    elif elapsed < prep + answer_seconds:
        phase, remaining = "answer", prep + answer_seconds - elapsed
    else:
        phase, remaining = "expired", 0
    timing.update({"phase": phase, "remaining_seconds": remaining, "elapsed_seconds": elapsed})
    return timing


def _question_overdue(interview, current_row, grace_seconds: int = 15) -> bool:
    """服务端计时对账：当前题已超过准备+作答窗口（含宽限）时返回 True。"""
    if current_row is None:
        return False
    started_at = current_row["started_at"]
    if not started_at:
        return False
    keys = interview.keys()
    prep = int(
        (interview["prep_seconds"] if "prep_seconds" in keys else None) or PREP_SECONDS
    )
    answer_seconds = int(
        (interview["answer_seconds"] if "answer_seconds" in keys else None)
        or ANSWER_SECONDS
    )
    try:
        elapsed = (datetime.now() - datetime.fromisoformat(started_at)).total_seconds()
    except (TypeError, ValueError):
        return False
    return elapsed > prep + answer_seconds + grace_seconds


@router.get("/job-titles")
def list_job_titles(user: dict = Depends(current_user)):
    """历史出现过的岗位名：筛选框要全量选项，只取当前页会漏掉其他页的岗位。"""
    with db_session() as conn:
        rows = conn.execute(
            "SELECT job_title, COUNT(*) AS cnt FROM interviews "
            "WHERE user_id = ? AND TRIM(job_title) <> '' "
            "GROUP BY job_title ORDER BY MAX(created_at) DESC, job_title LIMIT 200",
            (user["id"],),
        ).fetchall()
    return {
        "items": [
            {"job_title": str(row["job_title"]).strip(), "count": int(row["cnt"])}
            for row in rows
        ]
    }


@router.get("/insights/streak")
def practice_streak(user: dict = Depends(current_user)):
    """连续练习天数：今天或昨天有完成记录就算连续，最长连续按历史日期计算。"""
    with db_session() as conn:
        rows = conn.execute(
            "SELECT DISTINCT substr(finished_at, 1, 10) AS day FROM interviews "
            "WHERE user_id = ? AND status = 'finished' AND finished_at IS NOT NULL",
            (user["id"],),
        ).fetchall()
    days = {row["day"] for row in rows if row["day"]}
    if not days:
        return {"current": 0, "longest": 0, "last_date": None}

    def _as_date(value: str) -> date:
        return datetime.strptime(value, "%Y-%m-%d").date()

    ordered = sorted(_as_date(day) for day in days)
    longest = 1
    run = 1
    for index in range(1, len(ordered)):
        if (ordered[index] - ordered[index - 1]).days == 1:
            run += 1
        else:
            run = 1
        longest = max(longest, run)

    today = date.today()
    cursor = today if today.isoformat() in days else today - timedelta(days=1)
    current = 0
    while cursor.isoformat() in days:
        current += 1
        cursor -= timedelta(days=1)
    return {"current": current, "longest": longest, "last_date": max(days)}


@router.get("/insights/weak-points")
def weak_knowledge_points(
    limit: int = Query(5, ge=1, le=20),
    user: dict = Depends(current_user),
):
    """跨面试薄弱知识点排行：按平均掌握度升序，并给出前后半程变化。"""
    with db_session() as conn:
        interviews = conn.execute(
            "SELECT id FROM interviews WHERE status IN ('finished', 'expired') "
            "AND user_id = ? ORDER BY created_at ASC, id ASC",
            (user["id"],),
        ).fetchall()
        question_map: dict[int, list[dict]] = {}
        for chunk_ids in _chunks([int(item["id"]) for item in interviews]):
            placeholders = ",".join("?" for _ in chunk_ids)
            for row in conn.execute(
                "SELECT interview_id, idx, category, skill_tags, answer_score, "
                f"follow_up_score, follow_up2_score FROM questions "
                f"WHERE interview_id IN ({placeholders}) ORDER BY interview_id, idx",
                chunk_ids,
            ).fetchall():
                question_map.setdefault(int(row["interview_id"]), []).append(
                    {
                        "idx": row["idx"],
                        "category": row["category"],
                        "skill_tags": loads(row["skill_tags"], []) or [],
                        "answer_score": row["answer_score"],
                        "follow_up_score": row["follow_up_score"],
                        "follow_up2_score": row["follow_up2_score"],
                    }
                )
        snapshots = []
        for item in interviews:
            points = coach.build_knowledge_points(question_map.get(int(item["id"]), []))
            if points:
                snapshots.append(points)
        memory = agent_trace.memory_snapshot(conn, user["id"])

    buckets: dict[str, list[int]] = {}
    earliest: dict[str, int] = {}
    latest: dict[str, int] = {}
    for points in snapshots:
        for point in points:
            name = point["name"]
            buckets.setdefault(name, []).append(
                int(point["score"]) * int(point["count"])
            )
            buckets[name].append(int(point["count"]))
            if name not in earliest:
                earliest[name] = int(point["score"])
            latest[name] = int(point["score"])

    items = []
    for name, values in buckets.items():
        weights = values[1::2]
        scores = values[0::2]
        total = sum(weights)
        if not total:
            continue
        average = round(sum(scores) / total)
        items.append(
            {
                "name": name,
                "score": average,
                "count": total,
                "level": coach.score_level(average),
                "delta": latest.get(name, average) - earliest.get(name, average),
            }
        )
    items.sort(key=lambda item: (item["score"], -item["count"], item["name"]))
    return {"items": items[:limit], "total": len(items), "memory": memory}


@router.get("/insights/trend")
def score_trend(
    job_title: str = Query(""),
    limit: int = Query(10, ge=1, le=30),
    user: dict = Depends(current_user),
):
    """最近 N 次同岗位（或全部已完成）面试的总分与六维趋势。"""
    where = ["status IN ('finished', 'expired')", "user_id = ?"]
    params: list[object] = [user["id"]]
    if job_title.strip():
        where.append("job_title LIKE ?")
        params.append(f"%{job_title.strip()}%")
    with db_session() as conn:
        rows = conn.execute(
            f"SELECT id, job_title, created_at FROM interviews WHERE {' AND '.join(where)} "
            "ORDER BY created_at DESC, id DESC LIMIT ?",
            (*params, limit),
        ).fetchall()
        report_map: dict[int, object] = {}
        for chunk_ids in _chunks([int(row["id"]) for row in rows]):
            placeholders = ",".join("?" for _ in chunk_ids)
            for report_row in conn.execute(
                "SELECT interview_id, total_score, dimension_scores_json FROM reports "
                f"WHERE interview_id IN ({placeholders}) AND is_current = 1 "
                "ORDER BY interview_id, id DESC",
                chunk_ids,
            ).fetchall():
                report_map.setdefault(int(report_row["interview_id"]), report_row)
        points = []
        for row in reversed(rows):
            report_row = report_map.get(int(row["id"]))
            if not report_row:
                continue
            points.append(
                {
                    "interview_id": row["id"],
                    "job_title": row["job_title"],
                    "created_at": row["created_at"],
                    "total_score": report_row["total_score"],
                    "dimension_scores": loads(report_row["dimension_scores_json"], {}) or {},
                }
            )
    return {
        "items": points,
        "job_title": job_title.strip(),
        "dimension_labels": dict(DIMENSIONS),
    }


@router.get("/insights/growth")
def growth_insights(
    job_title: str = Query(""),
    limit: int = Query(10, ge=1, le=30),
    user: dict = Depends(current_user),
):
    """同岗位成长：最近 N 场总分、六维、薄弱知识点与下一步建议。"""
    keyword = " ".join(job_title.split())
    where = ["status IN ('finished', 'expired')", "user_id = ?"]
    params: list[object] = [user["id"]]
    if keyword:
        where.append("job_title LIKE ?")
        params.append(f"%{keyword}%")

    with db_session() as conn:
        rows = conn.execute(
            f"SELECT id, mode, created_at FROM interviews WHERE {' AND '.join(where)} "
            "ORDER BY created_at DESC, id DESC LIMIT ?",
            (*params, limit),
        ).fetchall()

        report_map: dict[int, object] = {}
        question_map: dict[int, list[dict]] = {}
        for chunk_ids in _chunks([int(row["id"]) for row in rows]):
            placeholders = ",".join("?" for _ in chunk_ids)
            for report_row in conn.execute(
                "SELECT interview_id, total_score, dimension_scores_json, suggestions_json "
                f"FROM reports WHERE interview_id IN ({placeholders}) AND is_current = 1 "
                "ORDER BY interview_id, id DESC",
                chunk_ids,
            ).fetchall():
                report_map.setdefault(int(report_row["interview_id"]), report_row)
            for item in conn.execute(
                "SELECT interview_id, idx, category, skill_tags, answer_score, "
                f"follow_up_score, follow_up2_score FROM questions "
                f"WHERE interview_id IN ({placeholders}) ORDER BY interview_id, idx",
                chunk_ids,
            ).fetchall():
                question_map.setdefault(int(item["interview_id"]), []).append(
                    {
                        "idx": item["idx"],
                        "category": item["category"],
                        "skill_tags": loads(item["skill_tags"], []) or [],
                        "answer_score": item["answer_score"],
                        "follow_up_score": item["follow_up_score"],
                        "follow_up2_score": item["follow_up2_score"],
                    }
                )

        timeline: list[dict] = []
        snapshots: list[list[dict]] = []
        latest_suggestions: list[str] = []
        for row in reversed(rows):
            report_row = report_map.get(int(row["id"]))
            if not report_row:
                continue
            points = coach.build_knowledge_points(question_map.get(int(row["id"]), []))
            dimension_scores = loads(report_row["dimension_scores_json"], {}) or {}
            total_score = int(report_row["total_score"] or 0)
            suggestions = [
                str(item).strip()
                for item in (loads(report_row["suggestions_json"], []) or [])
                if str(item).strip()
            ]
            timeline.append(
                {
                    "interview_id": row["id"],
                    "created_at": row["created_at"],
                    "mode": row["mode"],
                    "total_score": total_score,
                    "delta": None,
                    "dimension_scores": dimension_scores,
                }
            )
            snapshots.append(points)
            latest_suggestions = suggestions

    if not timeline:
        return {
            "job_title": keyword,
            "limit": limit,
            "sessions": 0,
            "summary": None,
            "timeline": [],
            "dimensions": [],
            "weak_points": [],
            "milestones": [],
            "next_focus": [],
            "growth_level": None,
            "reference": None,
        }

    for index in range(1, len(timeline)):
        timeline[index]["delta"] = (
            int(timeline[index]["total_score"])
            - int(timeline[index - 1]["total_score"])
        )

    scores = [int(item["total_score"]) for item in timeline]
    first = timeline[0]
    last = timeline[-1]
    best_index = max(range(len(scores)), key=lambda index: scores[index])
    summary = {
        "first_score": scores[0],
        "latest_score": scores[-1],
        "best_score": max(scores),
        "average": round(sum(scores) / len(scores)),
        "total_delta": scores[-1] - scores[0],
        "first_at": first["created_at"],
        "latest_at": last["created_at"],
    }

    # 参考带：只基于本人同岗位历史，不引外部基准，也不宣称行业标准。
    average_score = summary["average"]
    reference = {
        "average": average_score,
        "low": max(0, average_score - 8),
        "high": min(100, average_score + 8),
        "sessions": len(scores),
        "basis": "本人在该岗位的历史均分",
    }

    first_dims = first["dimension_scores"] or {}
    last_dims = last["dimension_scores"] or {}
    dimensions = []
    for key, label in DIMENSIONS:
        before, after = first_dims.get(key), last_dims.get(key)
        try:
            before_value = int(before) if before is not None else None
        except (TypeError, ValueError):
            before_value = None
        try:
            after_value = int(after) if after is not None else None
        except (TypeError, ValueError):
            after_value = None
        dimensions.append(
            {
                "key": key,
                "label": label,
                "first": before_value,
                "latest": after_value,
                "delta": (
                    after_value - before_value
                    if before_value is not None and after_value is not None
                    else None
                ),
            }
        )

    first_scores: dict[str, int] = {}
    first_seen: dict[str, int] = {}
    latest_scores: dict[str, int] = {}
    counts: dict[str, int] = {}
    for index, points in enumerate(snapshots):
        for point in points:
            name = point["name"]
            first_seen.setdefault(name, index)
            first_scores.setdefault(name, int(point["score"]))
            latest_scores[name] = int(point["score"])
            counts[name] = counts.get(name, 0) + int(point["count"])

    weak_points = []
    for name, score in latest_scores.items():
        first_score = first_scores.get(name)
        delta = score - first_score if first_score is not None else 0
        if len(snapshots) > 1 and first_seen.get(name) == len(snapshots) - 1:
            status = "new"
        elif delta >= 5:
            status = "improved"
        else:
            status = "remaining"
        weak_points.append(
            {
                "name": name,
                "score": score,
                "count": counts.get(name, 0),
                "level": coach.score_level(score),
                "delta": delta,
                "status": status,
            }
        )
    weak_points.sort(key=lambda item: (item["score"], -item["count"], item["name"]))
    weak_points = weak_points[:8]

    milestones = [
        {"key": "first", "label": "首场", "value": scores[0], "at": first["created_at"]},
        {
            "key": "best",
            "label": "最佳",
            "value": scores[best_index],
            "at": timeline[best_index]["created_at"],
        },
        {"key": "latest", "label": "最近", "value": scores[-1], "at": last["created_at"]},
    ]
    reach_index = next(
        (index for index, value in enumerate(scores) if value >= 70), None
    )
    if reach_index is not None:
        milestones.insert(
            1,
            {
                "key": "reach_70",
                "label": "首次达到 70 分",
                "value": scores[reach_index],
                "at": timeline[reach_index]["created_at"],
            },
        )

    next_focus = latest_suggestions[:3]
    if not next_focus:
        next_focus = [item["name"] for item in weak_points[:3]]

    return {
        "job_title": keyword,
        "limit": limit,
        "sessions": len(timeline),
        "summary": summary,
        "timeline": timeline,
        "dimensions": dimensions,
        "weak_points": weak_points,
        "milestones": milestones,
        "next_focus": next_focus,
        "growth_level": coach.compute_growth_level(timeline, dict(DIMENSIONS)),
        "reference": reference,
    }


@router.get("/insights/skill-profile")
def skill_profile(user: dict = Depends(current_user)):
    """跨岗位技能画像：按岗位聚合六维，再汇总跨岗位共性短板。

    数据只读本人已完成报告；知识点来自报告 extra_json，与成长页同源。
    """
    with db_session() as conn:
        rows = conn.execute(
            "SELECT i.id, i.job_title, i.created_at, r.total_score, "
            "r.dimension_scores_json, r.extra_json "
            "FROM interviews i JOIN reports r ON r.interview_id = i.id "
            "AND r.is_current = 1 "
            "WHERE i.user_id = ? AND r.status = 'ready' "
            "AND i.status IN ('finished', 'expired') ORDER BY i.created_at, i.id",
            (user["id"],),
        ).fetchall()

    jobs: dict[str, dict] = {}
    overall_dimensions: dict[str, list[float]] = {key: [] for key, _ in DIMENSIONS}
    skills: dict[str, dict] = {}
    for row in rows:
        title = (row["job_title"] or "").strip() or "未标注岗位"
        score = float(row["total_score"] or 0)
        entry = jobs.setdefault(
            title,
            {
                "job_title": title,
                "sessions": 0,
                "scores": [],
                "dimensions": {key: [] for key, _ in DIMENSIONS},
                "latest_at": "",
            },
        )
        entry["sessions"] += 1
        entry["scores"].append(score)
        entry["latest_at"] = row["created_at"]

        dimensions = loads(row["dimension_scores_json"], {}) or {}
        for key, _label in DIMENSIONS:
            value = dimensions.get(key)
            if value is None:
                continue
            entry["dimensions"][key].append(float(value))
            overall_dimensions[key].append(float(value))

        extra = loads(row["extra_json"], {}) or {}
        for item in extra.get("knowledge_points") or []:
            name = str(item.get("name") or "").strip()
            if not name:
                continue
            bucket = skills.setdefault(
                name, {"name": name, "scores": [], "jobs": set()}
            )
            bucket["scores"].append(int(item.get("score") or 0))
            bucket["jobs"].add(title)

    job_items: list[dict] = []
    for entry in jobs.values():
        dimensions = {
            key: round(sum(values) / len(values), 1)
            for key, values in entry["dimensions"].items()
            if values
        }
        scores = entry["scores"]
        job_items.append(
            {
                "job_title": entry["job_title"],
                "sessions": entry["sessions"],
                "avg_score": round(sum(scores) / len(scores), 1),
                "latest_score": round(scores[-1], 1),
                "best_score": round(max(scores), 1),
                "latest_at": entry["latest_at"],
                "dimensions": dimensions,
                "dimension_list": [
                    {
                        "key": key,
                        "label": label,
                        "value": dimensions.get(key, 0),
                    }
                    for key, label in DIMENSIONS
                ],
            }
        )
    job_items.sort(key=lambda item: (-item["sessions"], item["job_title"]))

    overall_scores = [
        float(row["total_score"] or 0) for row in rows
    ]
    skill_items = sorted(
        (
            {
                "name": item["name"],
                "score": round(sum(item["scores"]) / len(item["scores"])),
                "count": len(item["scores"]),
                "jobs": sorted(item["jobs"]),
            }
            for item in skills.values()
        ),
        key=lambda item: (item["score"], -item["count"], item["name"]),
    )[:12]

    return {
        "sessions": len(rows),
        "job_count": len(job_items),
        "jobs": job_items,
        "overall": {
            "sessions": len(rows),
            "avg_score": round(sum(overall_scores) / len(overall_scores), 1)
            if overall_scores
            else None,
            "dimensions": {
                key: round(sum(values) / len(values), 1)
                for key, values in overall_dimensions.items()
                if values
            },
        },
        "dimensions": [
            {
                "key": key,
                "label": label,
                "value": round(
                    sum(overall_dimensions[key]) / len(overall_dimensions[key]), 1
                )
                if overall_dimensions[key]
                else 0,
            }
            for key, label in DIMENSIONS
        ],
        "skills": skill_items,
    }


@router.get("/compare")
def compare_interviews(
    left_id: int = Query(..., ge=1),
    right_id: int = Query(..., ge=1),
    user: dict = Depends(current_user),
):
    """两次面试对比：总分、六维与知识点变化。"""
    if left_id == right_id:
        return error_response("INVALID_ARGUMENT", "请选择两次不同的面试", 422)
    with db_session() as conn:
        payloads = []
        for interview_id in (left_id, right_id):
            interview = conn.execute(
                "SELECT * FROM interviews WHERE id = ? AND user_id = ?",
                (interview_id, user["id"]),
            ).fetchone()
            if not interview:
                return error_response("NOT_FOUND", f"面试 {interview_id} 不存在", 404)
            report_row = conn.execute(
                "SELECT * FROM reports WHERE interview_id = ? AND is_current = 1 "
                "ORDER BY id DESC LIMIT 1",
                (interview_id,),
            ).fetchone()
            if not report_row:
                return error_response(
                    "NOT_FOUND", f"面试 {interview_id} 尚未生成报告", 404
                )
            question_rows = conn.execute(
                "SELECT * FROM questions WHERE interview_id = ? ORDER BY idx",
                (interview_id,),
            ).fetchall()
            payloads.append(
                {
                    "interview": _interview_dict(interview),
                    "report": _decorate_report(
                        conn, report_row, interview, question_rows
                    ),
                }
            )

    left, right = payloads
    snapshots = []
    for pair in payloads:
        report = pair["report"]
        snapshots.append(
            {
                "total_score": report["total_score"],
                "dimension_scores": report["dimension_scores"],
                "dimension_labels": report["dimension_labels"],
                "knowledge_points": report["knowledge_points"],
            }
        )
    comparison = coach.compare_snapshots(snapshots[0], snapshots[1])
    return {
        "left": {
            "id": left["interview"]["id"],
            "job_title": left["interview"]["job_title"],
            "mode_label": left["interview"]["mode_label"],
            "created_at": left["interview"]["created_at"],
            "total_score": left["report"]["total_score"],
            "dimension_scores": left["report"]["dimension_scores"],
        },
        "right": {
            "id": right["interview"]["id"],
            "job_title": right["interview"]["job_title"],
            "mode_label": right["interview"]["mode_label"],
            "created_at": right["interview"]["created_at"],
            "total_score": right["report"]["total_score"],
            "dimension_scores": right["report"]["dimension_scores"],
        },
        "comparison": comparison,
    }


@router.get("/{interview_id}")
def get_interview(interview_id: int, user: dict = Depends(current_user)):
    # 过期收尾里需要补报告时，只登记占位行，事务提交后再起后台线程，
    # 避免「打开面试详情」被 LLM 调用拖住几十秒。
    pending_reports: list[tuple[int, int, int]] = []
    with db_session() as conn:
        _sweep_expired(conn, user["id"], pending_out=pending_reports)
        row = conn.execute(
            "SELECT * FROM interviews WHERE id = ? AND user_id = ?",
            (interview_id, user["id"]),
        ).fetchone()
        if not row:
            return error_response("NOT_FOUND", "面试会话不存在", 404)
        question_rows = conn.execute(
            "SELECT * FROM questions WHERE interview_id = ? ORDER BY idx", (interview_id,)
        ).fetchall()

        current = None
        if row["status"] == "ongoing" and 1 <= row["current_index"] <= row["question_total"]:
            current = next(
                (item for item in question_rows if item["idx"] == row["current_index"]), None
            )
            # 当前题首次被读取时开始计时，刷新后可据此恢复倒计时。
            if current is not None and not current["started_at"]:
                started_at = _now()
                conn.execute(
                    "UPDATE questions SET started_at = ? WHERE id = ?",
                    (started_at, current["id"]),
                )
                current = conn.execute(
                    "SELECT * FROM questions WHERE id = ?", (current["id"],)
                ).fetchone()

    # 事务已提交，占位报告行可见，可以安全地交给后台线程生成正文。
    for queued in pending_reports:
        try:
            report_worker.start_report_generation(*queued)
        except Exception:
            logger.exception("expired_report_enqueue_failed %s", queued)

    data = _interview_dict(row)
    # 延后改写的前端据此判断题面是否已被后台换成 LLM 版本（ready / pending / failed / skipped）。
    data["rewrite_status"] = (loads(row["settings_json"], {}) or {}).get(
        "rewrite_status"
    ) or "ready"
    language = data.get("language") or "zh"
    data["answered_count"] = _answered_count(question_rows)
    data["questions"] = [_question_dict(item, language) for item in question_rows]
    data["current_question"] = _public_question(current, language) if current else None
    data["timing"] = _timing(row, current)
    data["blueprint"] = loads(row["blueprint_json"], {}) or {}
    return data


@router.get("/{interview_id}/trace")
def get_interview_trace(interview_id: int, user: dict = Depends(current_user)):
    """智能体决策轨迹：只对本人开放，供报告页与调试查看。"""
    with db_session() as conn:
        row = conn.execute(
            "SELECT id FROM interviews WHERE id = ? AND user_id = ?",
            (interview_id, user["id"]),
        ).fetchone()
        if not row:
            return error_response("NOT_FOUND", "面试会话不存在", 404)
        return {
            "interview_id": interview_id,
            "items": agent_trace.list_for_interview(conn, interview_id),
        }


@router.post("/{interview_id}/skip")
def skip_question(
    interview_id: int,
    payload: SkipRequest | None = None,
    user: dict = Depends(current_user),
):
    """跳过当前题：计 0 分并推进到下一题；全部处理完时提示可结束面试。"""
    with db_session() as conn:
        interview = conn.execute(
            "SELECT * FROM interviews WHERE id = ? AND user_id = ?",
            (interview_id, user["id"]),
        ).fetchone()
        if not interview:
            return error_response("NOT_FOUND", "面试会话不存在", 404)
        if interview["status"] == "finished":
            return error_response("INTERVIEW_FINISHED", "面试已结束，无法跳过题目", 409)
        if interview["status"] == "expired":
            return error_response("INTERVIEW_EXPIRED", "面试已过期，无法跳过题目", 409)

        question_rows = conn.execute(
            "SELECT * FROM questions WHERE interview_id = ? ORDER BY idx", (interview_id,)
        ).fetchall()
        if _expire_if_stale(conn, interview, question_rows):
            return error_response("INTERVIEW_EXPIRED", "面试已过期，无法跳过题目", 409)
        _touch_active(conn, interview_id)
        current = next(
            (item for item in question_rows if item["idx"] == interview["current_index"]),
            None,
        )
        if (
            current is not None
            and payload is not None
            and payload.question_index is not None
            and current["idx"] != payload.question_index
        ):
            return error_response(
                "QUESTION_CHANGED", "题目已切换，请刷新后重试", 409
            )
        if current is not None and current["answer_score"] is not None:
            # 幂等：同一题重复跳过 / 响应丢失后重试时，不再跳过下一题。
            return error_response(
                "QUESTION_ALREADY_ANSWERED", "本题已处理，请勿重复跳过", 409
            )
        if current is None:
            question_rows = conn.execute(
                "SELECT * FROM questions WHERE interview_id = ? ORDER BY idx",
                (interview_id,),
            ).fetchall()
            return {
                "answered_count": _answered_count(question_rows),
                "question_total": interview["question_total"],
                "all_done": True,
                "question": None,
                "skipped_count": sum(
                    1 for item in question_rows if item["skipped"] == 1
                ),
            }

        conn.execute(
            "UPDATE questions SET skipped = 1, answer_score = 0, feedback_json = ? "
            "WHERE id = ?",
            (dumps(SKIP_FEEDBACK), current["id"]),
        )
        next_row = next(
            (
                item for item in question_rows
                if item["idx"] > current["idx"] and item["answer_score"] is None
            ),
            None,
        )
        next_index = next_row["idx"] if next_row else current["idx"] + 1
        conn.execute(
            "UPDATE interviews SET current_index = ? WHERE id = ?",
            (next_index, interview_id),
        )
        if next_row is not None:
            conn.execute(
                "UPDATE questions SET started_at = ? WHERE id = ?",
                (_now(), next_row["id"]),
            )

        question_rows = conn.execute(
            "SELECT * FROM questions WHERE interview_id = ? ORDER BY idx", (interview_id,)
        ).fetchall()
        next_question = next(
            (item for item in question_rows if item["idx"] == next_index), None
        )
        return {
            "answered_count": _answered_count(question_rows),
            "question_total": interview["question_total"],
            "all_done": all(item["answer_score"] is not None for item in question_rows),
            "question": _public_question(next_question, _language_of(interview)) if next_question else None,
            "skipped_count": sum(1 for item in question_rows if item["skipped"] == 1),
        }


@router.post("/{interview_id}/retake")
def retake_question(
    interview_id: int,
    payload: RetakeRequest | None = None,
    user: dict = Depends(current_user),
):
    """重录当前可重录题：最近一道已提交作答的题。次数按模式受限，重置作答与追问。"""
    with db_session() as conn:
        interview = conn.execute(
            "SELECT * FROM interviews WHERE id = ? AND user_id = ?",
            (interview_id, user["id"]),
        ).fetchone()
        if not interview:
            return error_response("NOT_FOUND", "面试会话不存在", 404)
        if interview["status"] == "finished":
            return error_response("INTERVIEW_FINISHED", "面试已结束，无法重录", 409)
        if interview["status"] == "expired":
            return error_response("INTERVIEW_EXPIRED", "面试已过期，无法重录", 409)

        question_rows = conn.execute(
            "SELECT * FROM questions WHERE interview_id = ? ORDER BY idx", (interview_id,)
        ).fetchall()
        if _expire_if_stale(conn, interview, question_rows):
            return error_response("INTERVIEW_EXPIRED", "面试已过期，无法重录", 409)

        target = None
        if payload is not None and payload.question_index is not None:
            # 指定题号时只允许重录该题；重复调用会因答案已清空而安全失败，避免误清上一题。
            target = next(
                (
                    item
                    for item in question_rows
                    if item["idx"] == payload.question_index
                    and (item["answer_text"] or "").strip()
                ),
                None,
            )
        else:
            target = next(
                (
                    item
                    for item in reversed(question_rows)
                    if (item["answer_text"] or "").strip()
                ),
                None,
            )
        if target is None:
            return error_response(
                "RETAKE_UNAVAILABLE", "当前没有可重录的已提交题目", 409
            )
        limit = RETAKE_LIMITS.get(interview["mode"], 1)
        keys = target.keys()
        retake_count = int(
            (target["retake_count"] if "retake_count" in keys else 0) or 0
        )
        if retake_count >= limit:
            return error_response(
                "RETAKE_LIMIT_REACHED", f"本题最多可重录 {limit} 次", 409
            )

        now = _now()
        history = _retake_history(target, include_answer=True)
        history.append(
            {
                "attempt": retake_count + 1,
                "answer_score": target["answer_score"],
                "started_at": target["started_at"],
                "retaken_at": now,
                "feedback": loads(target["feedback_json"], {}) or {},
                "answer_text": target["answer_text"] or "",
            }
        )
        history = history[-5:]
        conn.execute(
            "UPDATE questions SET answer_text = NULL, code_text = NULL, "
            "answer_score = NULL, "
            "feedback_json = NULL, follow_up_text = NULL, follow_up_answer = NULL, "
            "follow_up_score = NULL, follow_up_gap = '', follow_up2_text = NULL, "
            "follow_up2_answer = NULL, follow_up2_score = NULL, follow_up2_gap = '', "
            "skipped = 0, retake_history_json = ?, "
            "retake_count = retake_count + 1, started_at = ? WHERE id = ?",
            (dumps(history), now, target["id"]),
        )
        conn.execute(
            "UPDATE interviews SET current_index = ?, last_active_at = ? WHERE id = ?",
            (target["idx"], now, interview_id),
        )
        # 重录后旧录像已与新的文本/评分不一致，直接删除，避免报告里回放错配。
        purge_recordings(
            conn,
            "interview_id = ? AND question_index = ?",
            (interview_id, target["idx"]),
        )
        updated = conn.execute(
            "SELECT * FROM questions WHERE id = ?", (target["id"],)
        ).fetchone()

    analytics_service.record_event(
        user["id"],
        "interview_retry",
        {"idx": target["idx"]},
        interview_id=interview_id,
    )
    return {
        "question": _public_question(updated, _language_of(interview)),
        "retake_count": retake_count + 1,
        "retake_limit": limit,
    }


def _maybe_replace_for_adaptive(
    conn, interview, question_rows, next_question, score: int
) -> list[dict]:
    """自适应难度：按刚得分升降下一题档位，并从同方向题库补题替换。"""
    current = next_question["difficulty"]
    if current not in DIFFICULTY_ORDER:
        return []
    position = DIFFICULTY_ORDER.index(current)
    if score >= 80:
        target = position + 1
    elif score < 60:
        target = position - 1
    else:
        return []
    target = max(0, min(len(DIFFICULTY_ORDER) - 1, target))
    new_difficulty = DIFFICULTY_ORDER[target]
    if new_difficulty == current:
        return []

    used_ids = {
        row["bank_id"]
        for row in question_rows
        if "bank_id" in row.keys() and row["bank_id"] is not None
    }
    domain = (interview["domain"] if "domain" in interview.keys() else None) or "it"
    resume_row = conn.execute(
        "SELECT parsed_json FROM resumes WHERE id = ?", (interview["resume_id"],)
    ).fetchone()
    parsed = (loads(resume_row["parsed_json"], {}) if resume_row else {}) or {}
    replacement = question_bank.pick_replacement(
        domain,
        new_difficulty,
        used_ids,
        prefer_category=next_question["category"],
        parsed=parsed,
        user_id=interview["user_id"],
    )
    if replacement is None:
        return []
    # 自适应补题同样要跟随面试语言，避免英文面试中途插入中文题。
    replacement = interviewer.apply_language(
        [replacement], _language_of(interview), domain
    )[0]

    conn.execute(
        "UPDATE questions SET text = ?, category = ?, dimension = ?, difficulty = ?, "
        "hint = ?, skill_tags = ?, bank_id = ? WHERE id = ?",
        (
            replacement["text"],
            replacement["category"],
            replacement["dimension"],
            replacement["difficulty"],
            replacement["hint"],
            dumps(replacement["skill_tags"]),
            replacement["id"],
            next_question["id"],
        ),
    )
    changes = loads(interview["difficulty_changes_json"], []) or []
    changes.append(
        {
            "after_idx": next_question["idx"],
            "from": current,
            "to": new_difficulty,
            "reason": int(score),
        }
    )
    conn.execute(
        "UPDATE interviews SET difficulty_changes_json = ? WHERE id = ?",
        (dumps(changes), interview["id"]),
    )
    return changes


@router.post("/{interview_id}/answers")
def submit_answer(
    interview_id: int, payload: AnswerRequest, user: dict = Depends(current_user)
):
    # 必须在 _sanitize_fields 之前记录提交意图：清洗会把 None 统一变成空字符串，
    # 之后再判断 follow_up 字段是否“存在”就永远为真。
    if payload.follow_up2_answer is not None:
        intent_name = "follow_up2"
    elif payload.follow_up_answer is not None:
        intent_name = "follow_up"
    else:
        intent_name = "main"

    guarded = _sanitize_fields(
        payload.answer,
        payload.code,
        payload.follow_up_answer or "",
        payload.follow_up2_answer or "",
    )
    if guarded is None:
        return error_response(
            "CONTENT_BLOCKED", "作答内容包含敏感词，请修改后重试", 422
        )
    payload.answer, payload.code, payload.follow_up_answer, payload.follow_up2_answer = guarded

    answer_first_props: dict | None = None
    with db_session() as conn:
        interview = conn.execute(
            "SELECT * FROM interviews WHERE id = ? AND user_id = ?",
            (interview_id, user["id"]),
        ).fetchone()
        if not interview:
            return error_response("NOT_FOUND", "面试会话不存在", 404)
        language = _language_of(interview)
        if interview["status"] == "finished":
            return error_response("INTERVIEW_FINISHED", "面试已结束，无法继续作答", 409)
        if interview["status"] == "expired":
            return error_response("INTERVIEW_EXPIRED", "面试已过期，无法继续作答", 409)

        question_rows = conn.execute(
            "SELECT * FROM questions WHERE interview_id = ? ORDER BY idx", (interview_id,)
        ).fetchall()
        if _expire_if_stale(conn, interview, question_rows):
            return error_response("INTERVIEW_EXPIRED", "面试已过期，无法继续作答", 409)
        _touch_active(conn, interview_id)
        pending = conn.execute(
            "SELECT * FROM questions WHERE interview_id = ? AND follow_up_text IS NOT NULL "
            "AND follow_up_score IS NULL ORDER BY idx DESC LIMIT 1",
            (interview_id,),
        ).fetchone()
        pending2 = conn.execute(
            "SELECT * FROM questions WHERE interview_id = ? AND follow_up2_text IS NOT NULL "
            "AND follow_up2_score IS NULL ORDER BY idx DESC LIMIT 1",
            (interview_id,),
        ).fetchone()

        current = next(
            (
                item for item in question_rows
                if item["idx"] == interview["current_index"]
            ),
            None,
        )
        # 幂等校验：目标由提交意图决定（清洗前已记录），再用客户端题号核对，
        # 避免响应丢失后的重试被写到下一题。
        if intent_name == "follow_up2":
            intent_target = pending2
        elif intent_name == "follow_up":
            intent_target = pending
        else:
            intent_target = current
        mismatch = payload.question_index is not None and (
            intent_target is None
            or int(intent_target["idx"]) != int(payload.question_index)
        )
        if mismatch:
            return error_response(
                "QUESTION_CHANGED", "题目已切换，请刷新后重试", 409
            )
        if intent_name == "follow_up2":
            if pending2 is None:
                return error_response(
                    "QUESTION_ALREADY_ANSWERED", "该追问已提交，请勿重复提交", 409
                )
            if not ((payload.follow_up2_answer or "").strip() or payload.timeout):
                return error_response(
                    "ANSWER_TOO_SHORT", "回答太简短，请补充更多细节（至少 20 字）", 422
                )
        elif intent_name == "follow_up":
            if pending is None:
                return error_response(
                    "QUESTION_ALREADY_ANSWERED", "该追问已提交，请勿重复提交", 409
                )
            if not ((payload.follow_up_answer or "").strip() or payload.timeout):
                return error_response(
                    "ANSWER_TOO_SHORT", "回答太简短，请补充更多细节（至少 20 字）", 422
                )
        elif pending2 is not None or pending is not None:
            # 存在未完成追问时又来提交主回答：属于旧页面重试，拒绝并让前端刷新。
            return error_response(
                "QUESTION_ALREADY_ANSWERED", "请先完成当前追问", 409
            )

        follow_up2_answer = (payload.follow_up2_answer or "").strip()
        if pending2 is not None and (follow_up2_answer or payload.timeout):
            timed_out = payload.timeout and len(re.sub(r"\s+", "", follow_up2_answer)) < 20
            if timed_out:
                follow_up2_answer = follow_up2_answer or TIMEOUT_ANSWER
                result = {
                    "score": 0,
                    "strengths": [],
                    "improvements": [
                        "Answer timed out; this follow-up is scored 0."
                        if language != "zh"
                        else "作答超时，本轮追问按 0 分计入"
                    ],
                    "engine": "timeout",
                }
            else:
                if len(re.sub(r"\s+", "", follow_up2_answer)) < 20:
                    return error_response(
                        "ANSWER_TOO_SHORT",
                        "Answer is too short. Please add more detail (at least 20 characters)."
                        if language != "zh"
                        else "回答太简短，请补充更多细节（至少 20 字）",
                        422,
                    )
                follow_up2_question = dict(pending2)
                follow_up2_question["text"] = pending2["follow_up2_text"]
                result = interviewer.evaluate_answer(
                    follow_up2_question, follow_up2_answer, interview["mode"], language
                )
            conn.execute(
                "UPDATE questions SET follow_up2_answer = ?, follow_up2_score = ?, "
                "engine = ? WHERE id = ?",
                (follow_up2_answer, result["score"], result["engine"], pending2["id"]),
            )
            return {
                "score": result["score"],
                "strengths": result["strengths"],
                "improvements": result["improvements"],
                "follow_up": None,
                "next_question": _public_question(current, language) if current else None,
                "engine": result["engine"],
                "follow_up2_score": result["score"],
                "mode": "follow_up2",
            }

        follow_up_answer = (payload.follow_up_answer or "").strip()
        if pending is not None and (follow_up_answer or payload.timeout):
            timed_out = payload.timeout and len(re.sub(r"\s+", "", follow_up_answer)) < 20
            if timed_out:
                follow_up_answer = follow_up_answer or TIMEOUT_ANSWER
                result = {
                    "score": 0,
                    "strengths": [],
                    "improvements": [
                        "Answer timed out; this follow-up is scored 0."
                        if language != "zh"
                        else "作答超时，本轮追问按 0 分计入"
                    ],
                    "engine": "timeout",
                }
            else:
                if len(re.sub(r"\s+", "", follow_up_answer)) < 20:
                    return error_response(
                        "ANSWER_TOO_SHORT",
                        "Answer is too short. Please add more detail (at least 20 characters)."
                        if language != "zh"
                        else "回答太简短，请补充更多细节（至少 20 字）",
                        422,
                    )
                follow_up_question = dict(pending)
                follow_up_question["text"] = pending["follow_up_text"]
                result = interviewer.evaluate_answer(
                    follow_up_question, follow_up_answer, interview["mode"], language
                )
            # 动态追问开启时，第一轮追问仍偏弱则追加第二轮（极速模式只做一轮）。
            follow_up2 = None
            if (
                interview["mode"] != "quick"
                and not timed_out
                and _settings_of(interview).get("dynamic_followup", True)
                and result["score"] < 75
                and not pending["follow_up2_text"]
            ):
                follow_up2 = interviewer.build_second_follow_up(
                    dict(pending), follow_up_answer, interview["mode"], language
                )
            conn.execute(
                "UPDATE questions SET follow_up_answer = ?, follow_up_score = ?, "
                "follow_up2_text = ?, follow_up2_gap = ?, engine = ? WHERE id = ?",
                (
                    follow_up_answer,
                    result["score"],
                    follow_up2["text"] if follow_up2 else None,
                    (follow_up2 or {}).get("gap") or "",
                    result["engine"],
                    pending["id"],
                ),
            )
            if follow_up2:
                engine_name, model_name = agent_trace.engine_meta(result.get("engine"))
                agent_trace.add(
                    conn,
                    interview_id,
                    "二轮追问",
                    "followup_second",
                    (
                        f"第 {pending['idx']} 题追问得分 {result['score']}，"
                        f"追加第二轮追问，缺口「{follow_up2.get('gap_label') or '继续深挖'}」。"
                    ),
                    question_idx=int(pending["idx"]),
                    engine=engine_name,
                    model=model_name,
                    tool_name="followup_policy",
                    tool_query=(follow_up2["text"] or "")[:120],
                    hits=1,
                )
            analytics_service.record_event(
                user["id"],
                "followup_skip" if timed_out else "followup_answered",
                {"index": int(pending["idx"])},
                interview_id=interview_id,
            )
            return {
                "score": result["score"],
                "strengths": result["strengths"],
                "improvements": result["improvements"],
                "follow_up": None,
                "follow_up2": follow_up2,
                "next_question": _public_question(current, language) if current else None,
                "engine": result["engine"],
                "follow_up_score": result["score"],
                "mode": "follow_up",
            }

        answer = (payload.answer or "").strip()
        current = next(
            (item for item in question_rows if item["idx"] == interview["current_index"]), None
        )
        if current is None:
            return error_response(
                "INTERVIEW_FINISHED", "所有题目已答完，请结束面试", 409
            )
        if current["answer_score"] is not None:
            # 幂等：本题已提交（常见于响应丢失后的重试），不再写入下一题。
            return error_response(
                "QUESTION_ALREADY_ANSWERED", "本题已提交，请勿重复提交", 409
            )

        timed_out = payload.timeout and len(re.sub(r"\s+", "", answer)) < 20
        # 不信任客户端单独上报的 timeout：严格计时模式下由服务端按题目开始时间对账。
        if (
            not timed_out
            and _settings_of(interview).get("strict_timing", True)
            and _question_overdue(interview, current)
        ):
            timed_out = True
        if timed_out:
            answer = answer or TIMEOUT_ANSWER
            result = {
                "score": 0,
                "strengths": [],
                "improvements": [
                    "Answer timed out; this question is scored 0."
                    if language != "zh"
                    else "作答超时，本题按 0 分计入"
                ],
                "follow_up": None,
                "engine": "timeout",
            }
        else:
            if len(re.sub(r"\s+", "", answer)) < 20:
                return error_response(
                    "ANSWER_TOO_SHORT",
                    "Answer is too short. Please add more detail (at least 20 characters)."
                    if language != "zh"
                    else "回答太简短，请补充更多细节（至少 20 字）",
                    422,
                )
            question = dict(current)
            question["skill_tags"] = loads(current["skill_tags"], []) or []
            result = interviewer.evaluate_answer(
                question, answer, interview["mode"], language
            )
            # 技术岗双考核：技术 / 设计题额外评估代码文本，思路 60% + 代码 40%。
            if (
                _settings_of(interview).get("dual_assessment")
                and current["category"] in {"technical", "design"}
            ):
                code_result = interviewer.evaluate_code(
                    question, payload.code, language
                )
                oral_score = int(result["score"])
                code_score = int(code_result["score"])
                result["oral_score"] = oral_score
                result["code_score"] = code_score
                result["code"] = code_result
                result["score"] = int(oral_score * 0.6 + code_score * 0.4 + 0.5)
                if not code_result["has_code"]:
                    result["score"] = int(oral_score * 0.7 + 0.5)
                result["strengths"] = (
                    result["strengths"] + code_result["strengths"]
                )[:3]
                result["improvements"] = (
                    result["improvements"] + code_result["improvements"]
                )[:3]

        # 关闭「动态追问」后不再生成新追问，已生成的旧追问仍可作答。
        if not _settings_of(interview).get("dynamic_followup", True):
            result["follow_up"] = None

        # 极速模式轻量追问：每题最多 1 次、每场最多 2 次；回答过短时补一次「具体做法」追问。
        if interview["mode"] == "quick" and not timed_out:
            if not result.get("follow_up"):
                delivery_raw = payload.delivery if isinstance(payload.delivery, dict) else {}
                speech_seconds = delivery_raw.get("speech_seconds")
                short_speech = (
                    str(delivery_raw.get("source") or "") == "speech"
                    and isinstance(speech_seconds, (int, float))
                    and not isinstance(speech_seconds, bool)
                    and float(speech_seconds) < 20
                )
                if len(re.sub(r"\s+", "", answer)) < 50 or short_speech:
                    result["follow_up"] = interviewer.build_short_follow_up(
                        dict(current), answer, language
                    )
            if result.get("follow_up"):
                used_followups = sum(
                    1 for item in question_rows if item.get("follow_up_text")
                )
                if used_followups >= 2:
                    result["follow_up"] = None

        engine_name, model_name = agent_trace.engine_meta(result.get("engine"))
        dimension_label = QUESTION_DIMENSION_LABELS.get(
            current["dimension"], "综合能力"
        )
        agent_trace.add(
            conn,
            interview_id,
            "评分",
            "answer_scoring",
            f"第 {current['idx']} 题得分 {result['score']}；评分维度「{dimension_label}」。",
            question_idx=int(current["idx"]),
            engine=engine_name,
            model=model_name,
            tool_name="answer_scorer",
            hits=1,
            fallback_reason="规则引擎评分" if (engine_name or "").lower() not in ("llm", "local-ft") else "",
        )
        follow_up = result.get("follow_up")
        agent_trace.add(
            conn,
            interview_id,
            "追问策略",
            "followup_decision",
            (
                f"第 {current['idx']} 题得分 {result['score']}，触发追问，"
                f"缺口「{follow_up.get('gap_label') or '待补充'}」，"
                f"聚焦「{dimension_label}」。"
                if follow_up
                else f"第 {current['idx']} 题得分 {result['score']}，未触发追问（阈值 70）。"
            ),
            question_idx=int(current["idx"]),
            engine=engine_name,
            model=model_name,
            tool_name="answer_gap_analysis",
            tool_query=((follow_up or {}).get("text") or "")[:120],
            hits=1 if follow_up else 0,
            fallback_reason=((follow_up or {}).get("reason") or ""),
        )
        if follow_up:
            analytics_service.record_event(
                user["id"],
                "followup_triggered",
                {"index": int(current["idx"])},
                interview_id=interview_id,
            )

        feedback = {
            "strengths": result["strengths"],
            "improvements": result["improvements"],
        }
        if result.get("code"):
            feedback["code"] = result["code"]
            feedback["oral_score"] = result.get("oral_score")
        delivery = _sanitize_delivery(payload.delivery)
        if delivery:
            feedback["delivery"] = delivery
        answered_before = any(
            item["answer_score"] is not None for item in question_rows
        )
        conn.execute(
            "UPDATE questions SET answer_text = ?, code_text = ?, answer_score = ?, "
            "feedback_json = ?, follow_up_text = ?, follow_up_gap = ?, engine = ? "
            "WHERE id = ?",
            (
                answer,
                (payload.code or "").strip() or None,
                result["score"],
                dumps(feedback),
                result["follow_up"]["text"] if result["follow_up"] else None,
                (result["follow_up"] or {}).get("gap") or "",
                result["engine"],
                current["id"],
            ),
        )
        if not answered_before:
            latency_ms = None
            if current["started_at"]:
                try:
                    latency_ms = int(
                        (
                            datetime.now()
                            - datetime.fromisoformat(current["started_at"])
                        ).total_seconds()
                        * 1000
                    )
                except (TypeError, ValueError):
                    latency_ms = None
            answer_first_props = (
                {"latency_ms": latency_ms} if latency_ms is not None else {}
            )
        next_index = interview["current_index"] + 1
        conn.execute(
            "UPDATE interviews SET current_index = ? WHERE id = ?",
            (next_index, interview_id),
        )
        next_question = next(
            (item for item in question_rows if item["idx"] == next_index), None
        )
        # 自适应难度：按刚得分升降下一题档位并补题替换。
        difficulty_changes: list[dict] = []
        if (
            interview["difficulty"] == "adaptive"
            and next_question is not None
            and next_question["answer_score"] is None
        ):
            difficulty_changes = _maybe_replace_for_adaptive(
                conn, interview, question_rows, next_question, result["score"]
            )
            if difficulty_changes:
                next_question = conn.execute(
                    "SELECT * FROM questions WHERE id = ?", (next_question["id"],)
                ).fetchone()
        # 进入下一题时立即开始计时，刷新或重进会话都能据此恢复倒计时。
        if next_question is not None:
            conn.execute(
                "UPDATE questions SET started_at = ? WHERE id = ?",
                (_now(), next_question["id"]),
            )
            next_question = conn.execute(
                "SELECT * FROM questions WHERE id = ?", (next_question["id"],)
            ).fetchone()

    if answer_first_props is not None:
        analytics_service.record_event(
            user["id"],
            "answer_first",
            answer_first_props,
            interview_id=interview_id,
        )

    return {
        "score": result["score"],
        "strengths": result["strengths"],
        "improvements": result["improvements"],
        "follow_up": result["follow_up"],
        "next_question": _public_question(next_question, language) if next_question else None,
        "difficulty_changes": difficulty_changes,
        "code": result.get("code"),
        "oral_score": result.get("oral_score"),
        "code_score": result.get("code_score"),
        "engine": result["engine"],
    }


def _sanitize_env_events(events) -> list[dict]:
    """校验环境事件：类型白名单、at_seconds 必须为数字，最多保留 50 条。"""
    sanitized: list[dict] = []
    for event in events or []:
        if not isinstance(event, dict):
            continue
        event_type = event.get("type")
        at_seconds = event.get("at_seconds")
        if event_type not in ENV_EVENT_TYPES:
            continue
        if isinstance(at_seconds, bool) or not isinstance(at_seconds, (int, float)):
            continue
        sanitized.append({"type": event_type, "at_seconds": at_seconds})
        if len(sanitized) >= ENV_EVENT_MAX_COUNT:
            break
    return sanitized


def _ensure_training_plans(
    conn,
    interview_id: int,
    extra: dict,
    user_id: int | None,
    language: str = "zh",
) -> None:
    """按薄弱知识点 Top3 生成 7 天训练计划；该面试已有计划则跳过。"""
    existing = conn.execute(
        "SELECT 1 FROM training_plans WHERE interview_id = ? LIMIT 1", (interview_id,)
    ).fetchone()
    if existing:
        return
    templates = (
        EN_TRAINING_TASK_TEMPLATES
        if interviewer._language_is_en(language)
        else TRAINING_TASK_TEMPLATES
    )
    points = [
        item for item in (extra.get("knowledge_points") or [])
        if int(item.get("count") or 0) > 0 and (item.get("name") or "").strip()
    ]
    # 自适应：把到期错题的技能点排进新计划，避免新计划只看出分不看复习。
    if user_id:
        due_rows = conn.execute(
            "SELECT skill_tags_json, category FROM wrong_questions "
            "WHERE user_id = ? AND status = 'open' "
            "AND (review_due_at IS NULL OR review_due_at <= ?) "
            "ORDER BY review_due_at ASC, wrong_count DESC LIMIT 6",
            (user_id, _now()),
        ).fetchall()
        due_names = []
        for row in due_rows:
            tags = loads(row["skill_tags_json"], []) or []
            name = str((tags[0] if tags else row["category"]) or "").strip()
            if name and name not in due_names:
                due_names.append(name)
        if due_names:
            existing_names = {str(item.get("name") or "").strip() for item in points}
            points = [
                {"name": name, "count": 1, "score": 0}
                for name in due_names[:2]
                if name not in existing_names
            ] + points
    points.sort(
        key=lambda item: (item.get("score", 0), -item.get("count", 0), item.get("name", ""))
    )
    created_at = _now()
    for point in points[:3]:
        name = point["name"].strip()
        for day in range(1, 8):
            try:
                conn.execute(
                    "INSERT INTO training_plans (user_id, interview_id, knowledge_point, "
                    "day_index, task_text, status, done_at, created_at) "
                    "VALUES (?, ?, ?, ?, ?, 0, NULL, ?)",
                    (
                        user_id,
                        interview_id,
                        name,
                        day,
                        templates[day - 1].format(day=day, kp=name),
                        created_at,
                    ),
                )
            except IntegrityError:
                # 并发生成报告时唯一键会拦下重复计划，跳过即可。
                continue


@router.post("/{interview_id}/finish")
def finish_interview(
    interview_id: int,
    payload: FinishRequest | None = None,
    user: dict = Depends(current_user),
):
    """结束面试并异步生成报告：立即返回 generating，前端轮询 report/status。"""
    created_new = False
    with db_session() as conn:
        # 行锁串行化并发结束请求，避免同一面试插入多条 is_current=1 报告。
        interview = conn.execute(
            "SELECT * FROM interviews WHERE id = ? AND user_id = ? FOR UPDATE",
            (interview_id, user["id"]),
        ).fetchone()
        if not interview:
            return error_response("NOT_FOUND", "面试会话不存在", 404)
        question_rows = conn.execute(
            "SELECT * FROM questions WHERE interview_id = ? ORDER BY idx", (interview_id,)
        ).fetchall()
        existing = conn.execute(
            "SELECT * FROM reports WHERE interview_id = ? AND is_current = 1 "
            "ORDER BY id DESC LIMIT 1",
            (interview_id,),
        ).fetchone()
        if existing:
            status = existing["status"] if "status" in existing.keys() else "ready"
            if status == "ready":
                return _decorate_report(conn, existing, interview, question_rows)
            if status == "generating":
                return {"status": "generating", "interview_id": interview_id}
            # failed：允许重新触发生成。
            # 重试时刷新 created_at，否则旧占位行会立刻再次命中补偿超时。
            conn.execute(
                "UPDATE reports SET status = 'generating', created_at = ? "
                "WHERE id = ? AND status = 'failed'",
                (_now(), existing["id"]),
            )
            report_id = existing["id"]
        else:
            env_events = _sanitize_env_events(payload.env_events if payload else None)
            conn.execute(
                "UPDATE interviews SET env_events_json = ? WHERE id = ?",
                (dumps(env_events), interview_id),
            )
            interview = conn.execute(
                "SELECT * FROM interviews WHERE id = ?", (interview_id,)
            ).fetchone()
            cursor = conn.execute(
                "INSERT INTO reports (interview_id, total_score, dimension_scores_json, "
                "strengths_json, weaknesses_json, suggestions_json, hire_verdict, "
                "engine, created_at, version, is_current, extra_json, status) "
                "VALUES (?, 0, '{}', '[]', '[]', '[]', '', '', ?, 1, 1, '{}', "
                "'generating')",
                (interview_id, _now()),
            )
            report_id = int(cursor.lastrowid)
            created_new = True
        finished_at = _now()
        conn.execute(
            "UPDATE interviews SET status = 'finished', finished_at = ? WHERE id = ?",
            (finished_at, interview_id),
        )

    # 占位行事务已提交，后台线程可安全读取。
    report_worker.start_report_generation(interview_id, report_id, user["id"])
    if created_new:
        analytics_service.record_event(
            user["id"],
            "interview_finished",
            {"job_title": interview["job_title"]},
            interview_id=interview_id,
        )
    return {"status": "generating", "interview_id": interview_id}


@router.get("/{interview_id}/report/status")
def report_status(interview_id: int, user: dict = Depends(current_user)):
    """报告生成进度：状态以 reports.status 为准，进度取自 worker 内存字典。"""
    with db_session() as conn:
        interview = conn.execute(
            "SELECT id FROM interviews WHERE id = ? AND user_id = ?",
            (interview_id, user["id"]),
        ).fetchone()
        if not interview:
            return error_response("NOT_FOUND", "面试会话不存在", 404)
        row = conn.execute(
            "SELECT * FROM reports WHERE interview_id = ? AND is_current = 1 "
            "ORDER BY id DESC LIMIT 1",
            (interview_id,),
        ).fetchone()
        if not row:
            return error_response("NOT_FOUND", "报告尚未生成，请先结束面试", 404)
        status = row["status"] if "status" in row.keys() else "ready"

    if status == "generating":
        progress = report_worker.get_progress(interview_id)
        if progress is None:
            stored = int(row["progress"] or 0) if "progress" in row.keys() else 0
            progress = {
                "progress": stored,
                "stage": report_worker.stage_for(stored),
            }
        with db_session() as conn:
            estimated = report_worker.estimate_seconds(conn)
        return {
            "status": "generating",
            "progress": progress["progress"],
            "estimated_seconds": estimated,
            "stage": progress.get("stage", ""),
        }
    if status == "ready":
        return {"status": "ready", "progress": 100, "estimated_seconds": 0, "stage": "生成完成"}
    return {"status": status, "progress": None, "estimated_seconds": None, "stage": ""}


@router.get("/{interview_id}/report.pdf")
def get_report_pdf(interview_id: int, user: dict = Depends(current_user)):
    try:
        from ..services.report_pdf import build_report_pdf
    except ImportError:
        return error_response(
            "PDF_UNAVAILABLE", "PDF 组件未安装，请安装 reportlab 后重试", 501
        )
    with db_session() as conn:
        interview = conn.execute(
            "SELECT * FROM interviews WHERE id = ? AND user_id = ?",
            (interview_id, user["id"]),
        ).fetchone()
        if not interview:
            return error_response("NOT_FOUND", "面试会话不存在", 404)
        report = conn.execute(
            "SELECT * FROM reports WHERE interview_id = ? AND is_current = 1 "
            "ORDER BY id DESC LIMIT 1",
            (interview_id,),
        ).fetchone()
        if not report:
            return error_response("NOT_FOUND", "报告尚未生成，请先结束面试", 404)
        question_rows = conn.execute(
            "SELECT * FROM questions WHERE interview_id = ? ORDER BY idx",
            (interview_id,),
        ).fetchall()
        report_data = _report_dict(
            report,
            _answered_count(question_rows),
            interview["question_total"],
            interview=interview,
            conn=conn,
        )

    report_data["created_at"] = report["created_at"]
    questions = [_question_dict(item, _language_of(interview)) for item in question_rows]
    pdf_bytes = build_report_pdf(
        dict(interview), report_data, questions, language=_language_of(interview)
    )
    analytics_service.record_event(
        user["id"],
        "report_exported",
        {"format": "pdf"},
        interview_id=interview_id,
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="interview_{interview_id}_report.pdf"'
        },
    )


@router.get("/{interview_id}/report")
def get_report(interview_id: int, user: dict = Depends(current_user)):
    with db_session() as conn:
        interview = conn.execute(
            "SELECT * FROM interviews WHERE id = ? AND user_id = ?",
            (interview_id, user["id"]),
        ).fetchone()
        if not interview:
            return error_response("NOT_FOUND", "面试会话不存在", 404)
        row = conn.execute(
            "SELECT * FROM reports WHERE interview_id = ? AND is_current = 1 "
            "ORDER BY id DESC LIMIT 1",
            (interview_id,),
        ).fetchone()
        if not row:
            return error_response("NOT_FOUND", "报告尚未生成，请先结束面试", 404)
        status = row["status"] if "status" in row.keys() else "ready"
        if status != "ready":
            return {"status": status, "interview_id": interview_id}
        question_rows = conn.execute(
            "SELECT * FROM questions WHERE interview_id = ? ORDER BY idx",
            (interview_id,),
        ).fetchall()
        payload = _decorate_report(conn, row, interview, question_rows)

    analytics_service.record_event(
        user["id"], "report_viewed", {}, interview_id=interview_id
    )
    return payload


@router.post("/{interview_id}/report/regenerate")
def regenerate_report(interview_id: int, user: dict = Depends(current_user)):
    """重新生成报告：同一面试 7 天内限 1 次，保留旧版本可追溯。"""
    with db_session() as conn:
        # 行锁串行化并发重新生成，避免两条 version 相同的 is_current 报告。
        interview = conn.execute(
            "SELECT * FROM interviews WHERE id = ? AND user_id = ? FOR UPDATE",
            (interview_id, user["id"]),
        ).fetchone()
        if not interview:
            return error_response("NOT_FOUND", "面试会话不存在", 404)
        current = conn.execute(
            "SELECT * FROM reports WHERE interview_id = ? AND is_current = 1 "
            "ORDER BY id DESC LIMIT 1",
            (interview_id,),
        ).fetchone()
        if not current:
            return error_response("NOT_FOUND", "报告尚未生成，请先结束面试", 404)

        versions = conn.execute(
            "SELECT version FROM reports WHERE interview_id = ?", (interview_id,)
        ).fetchall()
        if any(int(item["version"] or 1) > 1 for item in versions):
            return error_response("REPORT_REGENERATED", "该报告已重新生成过一次", 409)
        try:
            age_days = (
                datetime.now() - datetime.fromisoformat(current["created_at"])
            ).days
        except (TypeError, ValueError):
            age_days = 999
        if age_days > 7:
            return error_response("REPORT_EXPIRED", "报告超过 7 天，无法重新生成", 409)

        question_rows = conn.execute(
            "SELECT * FROM questions WHERE interview_id = ? ORDER BY idx", (interview_id,)
        ).fetchall()
        questions = [
            _question_dict(item, _language_of(interview)) for item in question_rows
        ]
    # 报告生成可能调用 LLM，放到事务外，避免长时间占用数据库连接与行锁。
    report = interviewer.build_report(
        dict(interview), questions, language=_language_of(interview)
    )
    with db_session() as conn:
        # 再次加锁校验，避免并发重新生成写出重复版本。
        conn.execute(
            "SELECT id FROM interviews WHERE id = ? AND user_id = ? FOR UPDATE",
            (interview_id, user["id"]),
        ).fetchone()
        versions = conn.execute(
            "SELECT version FROM reports WHERE interview_id = ?", (interview_id,)
        ).fetchall()
        if any(int(item["version"] or 1) > 1 for item in versions):
            return error_response("REPORT_REGENERATED", "该报告已重新生成过一次", 409)
        extra = _report_extra(conn, interview, questions, report["dimension_scores"])
        report["extra"].update(extra)
        wrong_book.upsert_from_questions(
            conn, interview["user_id"], interview_id, questions
        )
        created_at = _now()
        conn.execute("UPDATE reports SET is_current = 0 WHERE interview_id = ?", (interview_id,))
        next_version = max(int(item["version"] or 1) for item in versions) + 1
        conn.execute(
            "INSERT INTO reports (interview_id, total_score, dimension_scores_json, "
            "strengths_json, weaknesses_json, suggestions_json, hire_verdict, engine, "
            "created_at, version, is_current, extra_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)",
            (
                interview_id,
                report["total_score"],
                dumps(report["dimension_scores"]),
                dumps(report["strengths"]),
                dumps(report["weaknesses"]),
                dumps(report["suggestions"]),
                report["hire_verdict"],
                report["engine"],
                created_at,
                next_version,
                dumps(report["extra"]),
            ),
        )
        saved = conn.execute(
            "SELECT * FROM reports WHERE interview_id = ? AND is_current = 1 "
            "ORDER BY id DESC LIMIT 1",
            (interview_id,),
        ).fetchone()
        return _decorate_report(conn, saved, interview, question_rows)


FEEDBACK_RATINGS = {"accurate", "partly", "inaccurate"}
FEEDBACK_CATEGORIES = {
    "score_high",
    "score_low",
    "suggestion_vague",
    "question_irrelevant",
    "other",
}


@router.post("/{interview_id}/report/feedback")
def submit_report_feedback(
    interview_id: int, payload: FeedbackRequest, user: dict = Depends(current_user)
):
    if payload.rating not in FEEDBACK_RATINGS:
        return error_response("INVALID_ARGUMENT", "rating 仅支持 accurate / partly / inaccurate", 422)
    if payload.satisfaction is not None and not 1 <= payload.satisfaction <= 5:
        return error_response("INVALID_ARGUMENT", "satisfaction 需在 1–5 之间", 422)
    categories = [item for item in payload.categories if item in FEEDBACK_CATEGORIES]
    with db_session() as conn:
        interview = conn.execute(
            "SELECT id FROM interviews WHERE id = ? AND user_id = ?",
            (interview_id, user["id"]),
        ).fetchone()
        if not interview:
            return error_response("NOT_FOUND", "面试会话不存在", 404)
        report = conn.execute(
            "SELECT * FROM reports WHERE interview_id = ? AND is_current = 1 "
            "ORDER BY id DESC LIMIT 1",
            (interview_id,),
        ).fetchone()
        if not report:
            return error_response("NOT_FOUND", "报告尚未生成，请先结束面试", 404)
        created_at = _now()
        cursor = conn.execute(
            "INSERT INTO report_feedback (interview_id, report_id, rating, "
            "categories_json, message, satisfaction, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                interview_id,
                report["id"],
                payload.rating,
                dumps(categories),
                (payload.message or "").strip()[:500],
                payload.satisfaction,
                created_at,
            ),
        )
    return {
        "id": cursor.lastrowid,
        "rating": payload.rating,
        "categories": categories,
        "message": (payload.message or "").strip()[:500],
        "satisfaction": payload.satisfaction,
        "created_at": created_at,
    }


@router.post("/{interview_id}/share")
def create_share(interview_id: int, user: dict = Depends(current_user)):
    """生成报告分享链接：仅已结束/已过期且有报告；有效未撤销链接幂等复用。"""
    with db_session() as conn:
        interview = conn.execute(
            "SELECT * FROM interviews WHERE id = ? AND user_id = ?",
            (interview_id, user["id"]),
        ).fetchone()
        if not interview:
            return error_response("NOT_FOUND", "面试会话不存在", 404)
        if interview["status"] not in ("finished", "expired"):
            return error_response(
                "INTERVIEW_NOT_FINISHED", "面试尚未结束，暂不能分享报告", 409
            )
        report = conn.execute(
            "SELECT * FROM reports WHERE interview_id = ? AND is_current = 1 "
            "ORDER BY id DESC LIMIT 1",
            (interview_id,),
        ).fetchone()
        if not report:
            return error_response("NOT_FOUND", "报告尚未生成，无法分享", 404)
        report_status = report["status"] if "status" in report.keys() else "ready"
        if report_status != "ready":
            return error_response("REPORT_NOT_READY", "报告仍在生成中，请稍后再分享", 409)

        now = datetime.now()
        existing = conn.execute(
            "SELECT * FROM shares WHERE interview_id = ? AND revoked = 0 "
            "ORDER BY id DESC LIMIT 1",
            (interview_id,),
        ).fetchone()
        if existing:
            expires_at = _parse_ts(existing["expires_at"])
            if expires_at is not None and expires_at > now:
                return {
                    "token": existing["token"],
                    "url": f"#/share/{existing['token']}",
                    "expires_at": existing["expires_at"],
                    "reused": True,
                }

        token = secrets.token_urlsafe(16)
        expires_at = (now + timedelta(days=SHARE_TTL_DAYS)).isoformat(timespec="seconds")
        conn.execute(
            "INSERT INTO shares (interview_id, token, created_at, expires_at, revoked) "
            "VALUES (?, ?, ?, ?, 0)",
            (interview_id, token, _now(), expires_at),
        )
        return {
            "token": token,
            "url": f"#/share/{token}",
            "expires_at": expires_at,
            "reused": False,
        }


@router.delete("/{interview_id}/share")
def revoke_share(interview_id: int, user: dict = Depends(current_user)):
    """撤销该面试全部有效分享链接。"""
    with db_session() as conn:
        interview = conn.execute(
            "SELECT id FROM interviews WHERE id = ? AND user_id = ?",
            (interview_id, user["id"]),
        ).fetchone()
        if not interview:
            return error_response("NOT_FOUND", "面试会话不存在", 404)
        cursor = conn.execute(
            "UPDATE shares SET revoked = 1 WHERE interview_id = ? AND revoked = 0",
            (interview_id,),
        )
    return {"revoked": cursor.rowcount}


@router.delete("")
def delete_all_interviews(user: dict = Depends(current_user)):
    """清空当前用户的全部面试记录，保留简历等数据。"""
    with db_session() as conn:
        interview_ids = [
            int(row["id"])
            for row in conn.execute(
                "SELECT id FROM interviews WHERE user_id = ?", (user["id"],)
            ).fetchall()
        ]
        count = len(interview_ids)
        purge_interviews(conn, interview_ids)
        # 兜底：面试行已不在、只剩录像的行也要连文件一起清掉。
        purge_recordings(conn, "user_id = ?", (user["id"],))
    return {"deleted": count}


@router.delete("/{interview_id}")
def delete_interview(interview_id: int, user: dict = Depends(current_user)):
    with db_session() as conn:
        interview = conn.execute(
            "SELECT id FROM interviews WHERE id = ? AND user_id = ?",
            (interview_id, user["id"]),
        ).fetchone()
        if not interview:
            return error_response("NOT_FOUND", "面试会话不存在", 404)
        purge_interviews(conn, [interview_id])
    write_audit(user["id"], "interview_delete", "interview", interview_id, {})
    return Response(status_code=204)
