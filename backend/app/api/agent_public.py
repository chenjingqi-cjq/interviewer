"""公开 Agent API：供 Coze 等外部智能体创建面试会话、取题、提交作答与获取报告。

鉴权（简单静态 Key）：
- 配置 AGENT_API_KEY 后，请求需带 `X-Agent-Key: <key>` 或 `Authorization: Bearer <key>`；
- 未配置时仅允许本机（127.0.0.1）调用，便于本地联调。
限流：默认每身份 60 次/分钟，可用 AGENT_RATE_LIMIT_PER_MIN 调整。
"""
from __future__ import annotations

import os
import secrets
import threading
import time
from datetime import datetime

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from ..db import IntegrityError, db_session
from ..models import error_response
from ..services import resume_parser
from ..services.auth import hash_password
from ..services.job_domain import detect_domain
from . import interviews as interviews_api

router = APIRouter(prefix="/api/agent/v1", tags=["agent-public"])

AGENT_USERNAME = "agent_public"
DEFAULT_RATE_LIMIT = 60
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


def _rate_limit(request: Request):
    try:
        limit = max(1, int(os.getenv("AGENT_RATE_LIMIT_PER_MIN") or DEFAULT_RATE_LIMIT))
    except ValueError:
        limit = DEFAULT_RATE_LIMIT
    identity = _provided_key(request) or (
        request.client.host if request.client else "unknown"
    )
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
    return _authorize(request) or _rate_limit(request)


def _agent_user(conn) -> dict:
    """公开 Agent 会话统一挂在一个内部账号下，便于隔离与统计。"""
    row = conn.execute(
        "SELECT * FROM users WHERE username = ?", (AGENT_USERNAME,)
    ).fetchone()
    if row is None:
        try:
            cursor = conn.execute(
                "INSERT INTO users (username, password_hash, nickname, role, status, "
                "is_guest, created_at, last_login_at) "
                "VALUES (?, ?, 'Agent API', 'candidate', 'active', 0, ?, ?)",
                (
                    AGENT_USERNAME,
                    hash_password(secrets.token_hex(16)),
                    _now(),
                    _now(),
                ),
            )
            user_id = int(cursor.lastrowid)
        except IntegrityError:
            row = conn.execute(
                "SELECT * FROM users WHERE username = ?", (AGENT_USERNAME,)
            ).fetchone()
            if row is None:
                raise
            return dict(row)
        return {
            "id": user_id,
            "username": AGENT_USERNAME,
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

    with db_session() as conn:
        agent_user = _agent_user(conn)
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
        agent_user = _agent_user(conn)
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
        agent_user = _agent_user(conn)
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
        agent_user = _agent_user(conn)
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
        agent_user = _agent_user(conn)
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
