"""简历筛选接口。"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from ..db import db_session, dumps, loads
from ..models import error_response
from ..services.job_domain import detect_domain, domain_label
from ..services.screening import screen_resume
from .auth import current_user

router = APIRouter(tags=["screenings"])


class ScreenRequest(BaseModel):
    job_title: str = ""
    jd_text: str | None = None


@router.post("/api/resumes/{resume_id}/screen")
def create_screening(
    resume_id: int,
    payload: ScreenRequest | None = None,
    user: dict = Depends(current_user),
):
    jd_text = (payload.jd_text if payload else "") or ""
    if not jd_text.strip():
        return error_response("JD_REQUIRED", "请先填写岗位 JD", 422)
    job_title = (payload.job_title if payload else "") or ""

    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM resumes WHERE id = ? AND user_id = ?",
            (resume_id, user["id"]),
        ).fetchone()
    if not row:
        return error_response("NOT_FOUND", "简历不存在", 404)

    resume = {
        "parsed": loads(row["parsed_json"], {}) or {},
        "content_text": row["content_text"],
    }
    resume_domain = (row["domain"] if "domain" in row.keys() else None) or "it"
    # 优先按 JD / 岗位名称识别方向，缺失时回退简历自身方向。
    if (job_title or "").strip() or (jd_text or "").strip():
        domain = detect_domain(job_title, jd_text)
    else:
        domain = resume_domain
    # 筛选可能调用 LLM，放到事务外，避免长时间占用数据库连接。
    result = screen_resume(resume, jd_text, job_title, domain)

    created_at = datetime.now().isoformat(timespec="seconds")
    with db_session() as conn:
        cursor = conn.execute(
            "INSERT INTO screenings (user_id, resume_id, job_title, jd_text, score, "
            "matched_skills, missing_skills, risks, summary, verdict, details_json, "
            "engine, created_at, domain) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                user["id"],
                resume_id,
                job_title,
                jd_text,
                result["score"],
                dumps(result["matched_skills"]),
                dumps(result["missing_skills"]),
                dumps(result["risks"]),
                result["summary"],
                result["verdict"],
                dumps(result["details"]),
                result["engine"],
                created_at,
                domain,
            ),
        )
        screening_id = cursor.lastrowid

    return {
        "id": screening_id,
        "resume_id": resume_id,
        "job_title": job_title,
        "jd_text": jd_text,
        "score": result["score"],
        "matched_skills": result["matched_skills"],
        "missing_skills": result["missing_skills"],
        "risks": result["risks"],
        "summary": result["summary"],
        "verdict": result["verdict"],
        "details": result["details"],
        "engine": result["engine"],
        "created_at": created_at,
        "domain": domain,
        "domain_label": domain_label(domain),
    }
