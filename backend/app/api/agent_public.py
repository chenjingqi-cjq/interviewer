"""自研智能体的开放接口：供站内编排层与受信任的外部系统创建面试会话、取题、提交作答与获取报告。

鉴权（简单静态 Key）：
- 配置 AGENT_API_KEY 后，请求需带 `X-Agent-Key: <key>` 或 `Authorization: Bearer <key>`；
- 未配置时仅允许本机（127.0.0.1）调用，便于本地联调。
限流：默认每身份 60 次/分钟，可用 AGENT_RATE_LIMIT_PER_MIN 调整。
"""
from __future__ import annotations

import hashlib
import os
import secrets
import threading
import time
from datetime import date, datetime

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from ..db import IntegrityError, db_session
from ..models import error_response
from ..services import interviewer as interviewer_service
from ..services import resume_parser
from ..services.auth import hash_password
from ..services.job_domain import detect_domain
from . import interviews as interviews_api

router = APIRouter(prefix="/api/agent/v1", tags=["agent-public"])

AGENT_USERNAME = "agent_public"
DEFAULT_RATE_LIMIT = 60
DEFAULT_MONTHLY_QUOTA = 20000
_RATE_LOCK = threading.Lock()
_RATE_HITS: dict[str, list[float]] = {}


class AgentSessionRequest(BaseModel):
    job_title: str
    jd_text: str = ""
    resume_text: str = ""
    mode: str = "standard"
    difficulty: str = "adaptive"
    question_count: int = 8
    duration_minutes: int = 0
    language: str = "zh"
    settings: dict | None = None
    user_ref: str = ""


class AgentAnswerRequest(BaseModel):
    answer: str = ""
    code: str = ""
    timeout: bool = False


class AgentQuestionRequest(BaseModel):
    job_title: str = ""
    jd_text: str = ""
    skills: list[str] = []
    count: int = 5
    difficulty: str = "adaptive"
    language: str = "zh"


class AgentScoreRequest(BaseModel):
    question: str
    answer: str = ""
    category: str = "project"
    dimension: str = "project_depth"
    hint: str = ""
    difficulty: str = "mid"
    mode: str = "normal"
    language: str = "zh"


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _provided_key(request: Request) -> str:
    key = (request.headers.get("X-Agent-Key") or "").strip()
    if key:
        return key
    auth = (request.headers.get("Authorization") or "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return ""


def _authorize(request: Request):
    configured = (os.getenv("AGENT_API_KEY") or "").strip()
    provided = _provided_key(request)
    if configured:
        if provided and secrets.compare_digest(provided, configured):
            return None
        return error_response("UNAUTHORIZED", "无效的 Agent API Key", 401)
    host = request.client.host if request.client else ""
    if host in {"127.0.0.1", "::1", "localhost"}:
        return None
    return error_response(
        "AGENT_API_DISABLED", "未配置 AGENT_API_KEY，仅允许本机调用", 503
    )


def _rate_limit_value() -> int:
    try:
        return max(1, int(os.getenv("AGENT_RATE_LIMIT_PER_MIN") or DEFAULT_RATE_LIMIT))
    except ValueError:
        return DEFAULT_RATE_LIMIT


def _monthly_quota() -> int:
    try:
        return max(1, int(os.getenv("AGENT_MONTHLY_QUOTA") or DEFAULT_MONTHLY_QUOTA))
    except ValueError:
        return DEFAULT_MONTHLY_QUOTA


def _identity(request: Request) -> str:
    """调用方标识：优先 API Key 哈希，未配置时用来源 IP，避免日志里存明文 Key。"""
    raw = _provided_key(request) or (
        request.client.host if request.client else "unknown"
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _meter(request: Request):
    """累计调用量并校验月度配额；超限返回 429，供计费与告警对账。"""
    identity = _identity(request)
    day = date.today().isoformat()
    now = _now()
    try:
        with db_session() as conn:
            conn.execute(
                "INSERT INTO agent_usage (identity, day, calls, updated_at) "
                "VALUES (?, ?, 1, ?) ON DUPLICATE KEY UPDATE "
                "calls = calls + 1, updated_at = VALUES(updated_at)",
                (identity, day, now),
            )
            row = conn.execute(
                "SELECT COALESCE(SUM(calls), 0) AS n FROM agent_usage "
                "WHERE identity = ? AND day LIKE ?",
                (identity, f"{day[:7]}%"),
            ).fetchone()
    except Exception:
        # 用量表不可用时不影响主流程，只跳过计费校验。
        return None
    used = int(row["n"] or 0) if row else 0
    quota = _monthly_quota()
    if used > quota:
        return error_response(
            "QUOTA_EXCEEDED",
            f"本月调用已达上限 {quota} 次，请联系管理员调整 AGENT_MONTHLY_QUOTA",
            429,
        )
    return None


def _rate_limit(request: Request):
    limit = _rate_limit_value()
    identity = _identity(request)
    now = time.time()
    with _RATE_LOCK:
        hits = [item for item in _RATE_HITS.get(identity, []) if item > now - 60]
        if len(hits) >= limit:
            _RATE_HITS[identity] = hits
            return error_response(
                "RATE_LIMITED", f"Agent API 每分钟最多 {limit} 次，请稍后重试", 429
            )
        hits.append(now)
        _RATE_HITS[identity] = hits
    return None


def _guard(request: Request):
    return _authorize(request) or _rate_limit(request) or _meter(request)


def _request_ref(request: Request) -> str:
    """调用方的租户标识：优先请求头，其次 query，便于无状态隔离不同接入方。

    未提供 user_ref 时按 API Key / 来源 IP 派生，避免所有调用方共用同一个
    内部账号，导致可互相枚举会话。
    """
    raw = (
        request.headers.get("X-Agent-User-Ref")
        or request.query_params.get("user_ref")
        or ""
    ).strip()
    if raw:
        return str(raw)[:128]
    return f"api:{_identity(request)}"


def _agent_username(user_ref: str) -> str:
    ref = (user_ref or "").strip()
    if not ref:
        return AGENT_USERNAME
    # 每个 user_ref 一个内部账号，避免所有接入方共用同一账号、可互相读取会话。
    return "agent_" + hashlib.sha256(ref.encode("utf-8")).hexdigest()[:16]


def _agent_user(conn, user_ref: str = "") -> dict:
    """公开 Agent 会话挂在按 user_ref 派生的内部账号下，未提供时退回共享账号。"""
    username = _agent_username(user_ref)
    row = conn.execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()
    if row is None:
        try:
            cursor = conn.execute(
                "INSERT INTO users (username, password_hash, nickname, role, status, "
                "is_guest, created_at, last_login_at) "
                "VALUES (?, ?, 'Agent API', 'candidate', 'active', 0, ?, ?)",
                (
                    username,
                    hash_password(secrets.token_hex(16)),
                    _now(),
                    _now(),
                ),
            )
            user_id = int(cursor.lastrowid)
        except IntegrityError:
            row = conn.execute(
                "SELECT * FROM users WHERE username = ?", (username,)
            ).fetchone()
            if row is None:
                raise
            return dict(row)
        return {
            "id": user_id,
            "username": username,
            "is_guest": False,
            "role": "candidate",
        }
    return dict(row)


def _create_resume(conn, user_id: int, text: str, job_title: str, jd_text: str) -> int:
    filename = "agent_resume.txt"
    parsed = resume_parser.parse_resume(filename, "txt", text)
    domain = detect_domain(job_title, jd_text)
    cursor = conn.execute(
        "INSERT INTO resumes (user_id, filename, file_type, content_text, parsed_json, "
        "created_at, domain) VALUES (?, ?, 'txt', ?, ?, ?, ?)",
        (user_id, filename, text, _json(parsed), _now(), domain),
    )
    return int(cursor.lastrowid)


def _json(value) -> str:
    import json

    return json.dumps(value, ensure_ascii=False)


def _compact_question(question: dict | None) -> dict | None:
    if not question:
        return None
    return {
        "idx": question.get("idx"),
        "text": question.get("text"),
        "category": question.get("category"),
        "category_label": question.get("category_label"),
        "dimension": question.get("dimension"),
        "dimension_label": question.get("dimension_label"),
        "difficulty": question.get("difficulty"),
        "hint": question.get("hint"),
        "code_required": (question.get("category") or "")
        in {"technical", "design"},
    }


def _compact_report(report: dict) -> dict:
    return {
        "interview_id": report.get("interview_id"),
        "total_score": report.get("total_score"),
        "hire_verdict": report.get("hire_verdict"),
        "dimension_scores": report.get("dimension_scores") or {},
        "dimension_labels": report.get("dimension_labels") or {},
        "strengths": report.get("strengths") or [],
        "weaknesses": report.get("weaknesses") or [],
        "suggestions": report.get("suggestions") or [],
        "answered_count": report.get("answered_count"),
        "question_total": report.get("question_total"),
        "language": report.get("language") or "zh",
        "dual_assessment": report.get("dual_assessment") or {"enabled": False},
        "questions": [
            {
                "idx": item.get("idx"),
                "text": item.get("text"),
                "score": item.get("score"),
                "code_score": item.get("code_score"),
                "strengths": item.get("strengths") or [],
                "improvements": item.get("improvements") or [],
            }
            for item in (report.get("questions") or [])
        ],
    }


@router.post("/sessions")
def create_session(payload: AgentSessionRequest, request: Request):
    guarded = _guard(request)
    if guarded is not None:
        return guarded
    resume_text = (payload.resume_text or "").strip()
    if len(resume_text) < 30:
        return error_response(
            "RESUME_REQUIRED", "resume_text 至少需要 30 个字符", 422
        )
    job_title = (payload.job_title or "").strip()
    if not job_title:
        return error_response("JOB_TITLE_REQUIRED", "job_title 不能为空", 422)

    # 创建与后续请求使用同一套租户派生规则：未传 user_ref 时按调用方身份隔离。
    tenant_ref = (payload.user_ref or "").strip() or _request_ref(request)
    with db_session() as conn:
        agent_user = _agent_user(conn, tenant_ref)
        resume_id = _create_resume(
            conn, int(agent_user["id"]), resume_text, job_title, payload.jd_text or ""
        )

    settings = dict(payload.settings or {})
    settings.setdefault("speech_input", False)
    settings.setdefault("dynamic_followup", True)
    request_payload = interviews_api.CreateInterviewRequest(
        resume_id=resume_id,
        job_title=job_title,
        jd_text=payload.jd_text or "",
        mode=payload.mode or "standard",
        difficulty=payload.difficulty or "adaptive",
        question_count=int(payload.question_count or 8),
        duration_minutes=int(payload.duration_minutes or 0),
        settings=settings,
        language=payload.language or "zh",
        confirm_notice=True,
    )
    result = interviews_api._create_interview(
        request_payload, agent_user, skip_limits=True
    )
    if isinstance(result, JSONResponse):
        return result
    interview_id = result.get("interview_id")
    return {
        "session_id": interview_id,
        "interview_id": interview_id,
        "status": "ongoing",
        "job_title": result.get("job_title"),
        "mode": result.get("mode"),
        "mode_label": result.get("mode_label"),
        "language": result.get("language") or "zh",
        "question_total": result.get("question_total"),
        "current_question": _compact_question(result.get("current_question")),
        "next": f"/api/agent/v1/sessions/{interview_id}/question",
    }


@router.get("/sessions/{interview_id}/question")
def get_next_question(interview_id: int, request: Request):
    guarded = _guard(request)
    if guarded is not None:
        return guarded
    with db_session() as conn:
        agent_user = _agent_user(conn, _request_ref(request))
    data = interviews_api.get_interview(interview_id, agent_user)
    if isinstance(data, JSONResponse):
        return data
    if data.get("status") == "finished":
        return {
            "session_id": interview_id,
            "status": "finished",
            "message": "本场面试已结束，请调用 /report 获取报告",
            "report": f"/api/agent/v1/sessions/{interview_id}/report",
        }
    current = data.get("current_question")
    if not current:
        return {
            "session_id": interview_id,
            "status": "completed",
            "message": "题目已全部作答，请调用 /finish 生成报告",
            "finish": f"/api/agent/v1/sessions/{interview_id}/finish",
        }
    return {
        "session_id": interview_id,
        "status": "ongoing",
        "answered_count": data.get("answered_count"),
        "question_total": data.get("question_total"),
        "current_question": _compact_question(current),
    }


@router.post("/sessions/{interview_id}/answers")
def submit_agent_answer(
    interview_id: int, payload: AgentAnswerRequest, request: Request
):
    guarded = _guard(request)
    if guarded is not None:
        return guarded
    with db_session() as conn:
        agent_user = _agent_user(conn, _request_ref(request))
    result = interviews_api.submit_answer(
        interview_id,
        interviews_api.AnswerRequest(
            answer=payload.answer or "",
            code=payload.code or "",
            timeout=bool(payload.timeout),
        ),
        agent_user,
    )
    if isinstance(result, JSONResponse):
        return result
    next_question = result.get("next_question")
    all_answered = next_question is None and not result.get("follow_up")
    return {
        "session_id": interview_id,
        "score": result.get("score"),
        "oral_score": result.get("oral_score"),
        "code_score": result.get("code_score"),
        "strengths": result.get("strengths") or [],
        "improvements": result.get("improvements") or [],
        "code": result.get("code"),
        "follow_up": (result.get("follow_up") or {}).get("text"),
        "next_question": _compact_question(next_question),
        "all_answered": all_answered,
        "finish": (
            f"/api/agent/v1/sessions/{interview_id}/finish" if all_answered else None
        ),
    }


@router.post("/sessions/{interview_id}/finish")
def finish_agent_session(interview_id: int, request: Request):
    guarded = _guard(request)
    if guarded is not None:
        return guarded
    with db_session() as conn:
        agent_user = _agent_user(conn, _request_ref(request))
    result = interviews_api.finish_interview(
        interview_id, interviews_api.FinishRequest(), agent_user
    )
    if isinstance(result, JSONResponse):
        return result
    if result.get("status") == "ready":
        return {"session_id": interview_id, "status": "ready"}
    return {
        "session_id": interview_id,
        "status": "generating",
        "report": f"/api/agent/v1/sessions/{interview_id}/report",
    }


@router.get("/sessions/{interview_id}/report")
def get_agent_report(interview_id: int, request: Request):
    guarded = _guard(request)
    if guarded is not None:
        return guarded
    with db_session() as conn:
        agent_user = _agent_user(conn, _request_ref(request))
    for _ in range(12):
        status = interviews_api.report_status(interview_id, agent_user)
        if isinstance(status, JSONResponse):
            return status
        if status.get("status") == "ready":
            break
        if status.get("status") in {"failed"}:
            return error_response("REPORT_FAILED", "报告生成失败，请重新结束面试", 500)
        time.sleep(0.8)
    else:
        return JSONResponse(
            status_code=202,
            content={
                "session_id": interview_id,
                "status": "generating",
                "retry_after_seconds": 2,
            },
        )
    report = interviews_api.get_report(interview_id, agent_user)
    if isinstance(report, JSONResponse):
        return report
    return {
        "session_id": interview_id,
        "status": "ready",
        "report": _compact_report(report),
    }


@router.post("/questions")
def generate_agent_questions(payload: AgentQuestionRequest, request: Request):
    """独立出题：不创建面试，直接返回岗位题目，供编排层或受信任流程拼接。"""
    guarded = _guard(request)
    if guarded is not None:
        return guarded
    job_title = (payload.job_title or "").strip()
    if not job_title:
        return error_response("JOB_TITLE_REQUIRED", "job_title 不能为空", 422)
    count = max(3, min(12, int(payload.count or 5)))
    jd_text = payload.jd_text or ""
    domain = detect_domain(job_title, jd_text)
    skills = [str(item).strip() for item in (payload.skills or []) if str(item).strip()]
    questions, engine = interviewer_service.preview_questions(
        {"skills": skills},
        jd_text,
        count,
        domain=domain,
        difficulty=payload.difficulty or "adaptive",
        job_title=job_title,
        language=payload.language or "zh",
    )
    items = [
        {
            "idx": index,
            "text": question.get("text"),
            "category": question.get("category"),
            "dimension": question.get("dimension"),
            "difficulty": question.get("difficulty"),
            "hint": question.get("hint") or "",
            "focus": bool(question.get("focus")),
        }
        for index, question in enumerate(questions, start=1)
    ]
    return {
        "job_title": job_title,
        "domain": domain,
        "language": payload.language or "zh",
        "count": len(items),
        "engine": engine,
        "questions": items,
    }


@router.post("/score")
def score_agent_answer(payload: AgentScoreRequest, request: Request):
    """独立评分：对单题单答返回分数、优点、改进与追问，不落库。"""
    guarded = _guard(request)
    if guarded is not None:
        return guarded
    text = (payload.question or "").strip()
    if len(text) < 5:
        return error_response("QUESTION_REQUIRED", "question 至少 5 个字符", 422)
    result = interviewer_service.evaluate_answer(
        {
            "text": text,
            "category": payload.category or "project",
            "dimension": payload.dimension or "project_depth",
            "difficulty": payload.difficulty or "mid",
            "hint": payload.hint or "",
        },
        payload.answer or "",
        mode=payload.mode or "normal",
        language=payload.language or "zh",
    )
    return {
        "score": result.get("score"),
        "strengths": result.get("strengths") or [],
        "improvements": result.get("improvements") or [],
        "follow_up": result.get("follow_up"),
        "engine": result.get("engine") or "fallback",
    }


@router.get("/usage")
def agent_usage(request: Request):
    """查询当前调用方用量与配额，供接入方做用量展示与计费对账。"""
    guarded = _authorize(request) or _rate_limit(request)
    if guarded is not None:
        return guarded
    identity = _identity(request)
    today = date.today().isoformat()
    with db_session() as conn:
        today_row = conn.execute(
            "SELECT COALESCE(calls, 0) AS n FROM agent_usage "
            "WHERE identity = ? AND day = ?",
            (identity, today),
        ).fetchone()
        month_row = conn.execute(
            "SELECT COALESCE(SUM(calls), 0) AS n FROM agent_usage "
            "WHERE identity = ? AND day LIKE ?",
            (identity, f"{today[:7]}%"),
        ).fetchone()
    return {
        "identity": identity,
        "date": today,
        "today_calls": int(today_row["n"] or 0) if today_row else 0,
        "month_calls": int(month_row["n"] or 0) if month_row else 0,
        "monthly_quota": _monthly_quota(),
        "rate_limit_per_min": _rate_limit_value(),
    }


@router.get("/openapi.json", include_in_schema=False)
def agent_openapi_schema(request: Request):
    """自研编排层与受信任系统的 OpenAPI 3 描述，含鉴权、端点与请求体字段。"""
    base = str(request.base_url).rstrip("/")

    def body(ref: str) -> dict:
        return {
            "required": True,
            "content": {"application/json": {"schema": {"$ref": f"#/components/schemas/{ref}"}}},
        }

    def post_path(
        summary: str,
        operation_id: str,
        request_body: str | None = None,
        params=None,
    ) -> dict:
        item: dict = {
            "summary": summary,
            "operationId": operation_id,
            "responses": {"200": {"description": "OK"}},
        }
        if request_body:
            item["requestBody"] = body(request_body)
        if params:
            item["parameters"] = params
        return {"post": item}

    def get_path(summary: str, operation_id: str, params=None) -> dict:
        item: dict = {
            "summary": summary,
            "operationId": operation_id,
            "responses": {"200": {"description": "OK"}},
        }
        if params:
            item["parameters"] = params
        return {"get": item}

    session_id_param = {
        "name": "interview_id",
        "in": "path",
        "required": True,
        "schema": {"type": "integer"},
        "description": "会话 ID",
    }
    return {
        "openapi": "3.0.0",
        "info": {
            "title": "AI 求职面试官 · Agent API",
            "version": "1.0.0",
            "description": "创建模拟面试、出题、评分、生成报告。请求头 X-Agent-Key 传入服务端配置的 Key。",
        },
        "servers": [{"url": base}],
        "components": {
            "securitySchemes": {
                "AgentKey": {"type": "apiKey", "in": "header", "name": "X-Agent-Key"}
            },
            "schemas": {
                "SessionRequest": {
                    "type": "object",
                    "required": ["job_title", "resume_text"],
                    "properties": {
                        "job_title": {"type": "string", "description": "目标岗位"},
                        "resume_text": {"type": "string", "description": "简历纯文本，至少 30 字"},
                        "jd_text": {"type": "string", "description": "岗位 JD"},
                        "mode": {"type": "string", "enum": ["quick", "standard", "deep", "stress"]},
                        "difficulty": {"type": "string", "enum": ["adaptive", "basic", "mid", "hard"]},
                        "question_count": {"type": "integer", "default": 8},
                        "language": {"type": "string", "enum": ["zh", "en"], "default": "zh"},
                    },
                },
                "AnswerRequest": {
                    "type": "object",
                    "properties": {
                        "answer": {"type": "string"},
                        "code": {"type": "string"},
                        "timeout": {"type": "boolean"},
                    },
                },
                "QuestionRequest": {
                    "type": "object",
                    "required": ["job_title"],
                    "properties": {
                        "job_title": {"type": "string"},
                        "jd_text": {"type": "string"},
                        "skills": {"type": "array", "items": {"type": "string"}},
                        "count": {"type": "integer", "default": 5},
                        "difficulty": {"type": "string", "enum": ["adaptive", "basic", "mid", "hard"]},
                        "language": {"type": "string", "enum": ["zh", "en"], "default": "zh"},
                    },
                },
                "ScoreRequest": {
                    "type": "object",
                    "required": ["question"],
                    "properties": {
                        "question": {"type": "string"},
                        "answer": {"type": "string"},
                        "category": {"type": "string"},
                        "dimension": {"type": "string"},
                        "hint": {"type": "string"},
                        "difficulty": {"type": "string"},
                        "mode": {"type": "string"},
                        "language": {"type": "string", "enum": ["zh", "en"], "default": "zh"},
                    },
                },
            },
        },
        "security": [{"AgentKey": []}],
        "paths": {
            "/api/agent/v1/sessions": post_path(
                "创建面试会话", "create_session", "SessionRequest"
            ),
            "/api/agent/v1/sessions/{interview_id}/question": get_path(
                "获取当前题目", "get_question", [session_id_param]
            ),
            "/api/agent/v1/sessions/{interview_id}/answers": post_path(
                "提交作答", "submit_answer", "AnswerRequest", [session_id_param]
            ),
            "/api/agent/v1/sessions/{interview_id}/finish": post_path(
                "结束面试并触发报告", "finish_session", None, [session_id_param]
            ),
            "/api/agent/v1/sessions/{interview_id}/report": get_path(
                "获取报告", "get_report", [session_id_param]
            ),
            "/api/agent/v1/questions": post_path(
                "独立出题", "generate_questions", "QuestionRequest"
            ),
            "/api/agent/v1/score": post_path(
                "独立评分", "score_answer", "ScoreRequest"
            ),
            "/api/agent/v1/usage": get_path("查询用量与配额", "get_usage"),
        },
    }
