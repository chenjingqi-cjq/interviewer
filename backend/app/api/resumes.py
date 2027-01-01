"""简历上传、列表、详情与级联删除接口。"""

from __future__ import annotations

import re
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

from ..db import db_session, dumps, loads
from ..models import error_response
from ..services.cascade import purge_interviews
from ..services.diagnosis import diagnose_resume
from ..services.job_domain import detect_domain
from ..services.resume_parser import MAX_FILE_SIZE, ResumeParseError, validate_and_extract
from .auth import current_user

router = APIRouter(prefix="/api/resumes", tags=["resumes"])


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _preview(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()[:200]


def _row_to_resume(row, include_text: bool) -> dict:
    parsed = loads(row["parsed_json"], {}) or {}
    data = {
        "id": row["id"],
        "resume_id": row["id"],
        "filename": row["filename"],
        "file_type": row["file_type"],
        "parsed": parsed,
        "text_preview": _preview(row["content_text"]),
        "created_at": row["created_at"],
        "domain": (row["domain"] if "domain" in row.keys() else None) or "it",
    }
    if include_text:
        data["content_text"] = row["content_text"]
    return data


@router.post("")
def upload_resume(
    file: UploadFile = File(...),
    job_title: str = Form(""),
    jd_text: str = Form(""),
    user: dict = Depends(current_user),
):
    job_title = (job_title or "").strip()
    if not job_title:
        return error_response("JOB_TITLE_REQUIRED", "请选择或填写岗位名称", 422)
    if file.size is not None and file.size > MAX_FILE_SIZE:
        return error_response("FILE_TOO_LARGE", "文件大小不能超过 5MB", 400)

    try:
        data = file.file.read(MAX_FILE_SIZE + 1)
    finally:
        file.file.close()
    if len(data) > MAX_FILE_SIZE:
        return error_response("FILE_TOO_LARGE", "文件大小不能超过 5MB", 400)

    try:
        file_type, text, parsed = validate_and_extract(file.filename or "", data)
    except ResumeParseError as exc:
        return error_response(exc.code, exc.message, exc.status_code)

    created_at = _now()
    domain = detect_domain(job_title, jd_text)
    with db_session() as conn:
        cursor = conn.execute(
            "INSERT INTO resumes (user_id, filename, file_type, content_text, "
            "parsed_json, created_at, domain) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (user["id"], file.filename, file_type, text, dumps(parsed), created_at, domain),
        )
        resume_id = cursor.lastrowid

    return {
        "id": resume_id,
        "resume_id": resume_id,
        "filename": file.filename,
        "file_type": file_type,
        "job_title": job_title,
        "jd_text": jd_text,
        "parsed": parsed,
        "text_preview": _preview(text),
        "created_at": created_at,
        "domain": domain,
    }


@router.get("")
def list_resumes(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: dict = Depends(current_user),
):
    offset = (page - 1) * page_size
    with db_session() as conn:
        total = conn.execute(
            "SELECT COUNT(*) AS count FROM resumes WHERE user_id = ?", (user["id"],)
        ).fetchone()["count"]
        rows = conn.execute(
            "SELECT * FROM resumes WHERE user_id = ? "
            "ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
            (user["id"], page_size, offset),
        ).fetchall()
    return {
        "items": [_row_to_resume(row, include_text=False) for row in rows],
        "page": page,
        "page_size": page_size,
        "total": total,
        "total_pages": (total + page_size - 1) // page_size,
    }


@router.get("/{resume_id}")
def get_resume(resume_id: int, user: dict = Depends(current_user)):
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM resumes WHERE id = ? AND user_id = ?",
            (resume_id, user["id"]),
        ).fetchone()
    if not row:
        return error_response("NOT_FOUND", "简历不存在", 404)
    return _row_to_resume(row, include_text=True)


class DiagnoseRequest(BaseModel):
    jd_text: str = ""
    job_title: str = ""
    language: str = ""


def _analysis_payload(row) -> dict:
    data = loads(row["dimensions_json"], {}) or {}
    return {
        "id": row["id"],
        "resume_id": row["resume_id"],
        "overall_score": row["overall_score"],
        "dimensions": data.get("dimensions", {}),
        "dimension_labels": data.get("dimension_labels", {}),
        "strengths": loads(row["strengths_json"], []) or [],
        "weaknesses": loads(row["weaknesses_json"], []) or [],
        "highlights": loads(row["highlights_json"], []) or [],
        "summary": row["summary"],
        "engine": row["engine"],
        "created_at": row["created_at"],
    }


@router.post("/{resume_id}/diagnose")
def diagnose(
    resume_id: int,
    payload: DiagnoseRequest | None = None,
    user: dict = Depends(current_user),
):
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM resumes WHERE id = ? AND user_id = ?",
            (resume_id, user["id"]),
        ).fetchone()
        if not row:
            return error_response("NOT_FOUND", "简历不存在", 404)

        jd_text = ((payload.jd_text if payload else "") or "").strip()
        if not jd_text:
            # 未显式提供 JD 时，复用该简历最近一次的筛选 JD。
            screening = conn.execute(
                "SELECT jd_text FROM screenings WHERE resume_id = ? AND user_id = ? "
                "ORDER BY id DESC LIMIT 1",
                (resume_id, user["id"]),
            ).fetchone()
            if screening is not None:
                jd_text = screening["jd_text"] or ""

        parsed = loads(row["parsed_json"], {}) or {}
        language = (payload.language if payload else "") or ""
        result = diagnose_resume(parsed, row["content_text"], jd_text, language=language)
        created_at = _now()

        conn.execute(
            "DELETE FROM resume_analysis WHERE resume_id = ? AND user_id = ?",
            (resume_id, user["id"]),
        )
        cursor = conn.execute(
            "INSERT INTO resume_analysis (resume_id, user_id, overall_score, "
            "dimensions_json, strengths_json, weaknesses_json, highlights_json, "
            "summary, engine, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                resume_id,
                user["id"],
                result["overall_score"],
                dumps(
                    {
                        "dimensions": result["dimensions"],
                        "dimension_labels": result["dimension_labels"],
                    }
                ),
                dumps(result["strengths"]),
                dumps(result["weaknesses"]),
                dumps(result["highlights"]),
                result["summary"],
                result["engine"],
                created_at,
            ),
        )
        analysis_id = int(cursor.lastrowid)
        saved = conn.execute(
            "SELECT * FROM resume_analysis WHERE id = ?", (analysis_id,)
        ).fetchone()

    return _analysis_payload(saved)


@router.get("/{resume_id}/analysis")
def get_analysis(
    resume_id: int,
    lang: str = Query(""),
    user: dict = Depends(current_user),
):
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM resumes WHERE id = ? AND user_id = ?",
            (resume_id, user["id"]),
        ).fetchone()
        if not row:
            return error_response("NOT_FOUND", "简历不存在", 404)
        analysis = conn.execute(
            "SELECT * FROM resume_analysis WHERE resume_id = ? AND user_id = ? "
            "ORDER BY id DESC LIMIT 1",
            (resume_id, user["id"]),
        ).fetchone()
        if analysis is None:
            return error_response("NO_ANALYSIS", "尚未生成诊断，请先执行简历诊断", 404)
        # 指定语言时按请求语言重算文案（规则计算，成本很低），保证中英切换一致。
        if lang:
            screening = conn.execute(
                "SELECT jd_text FROM screenings WHERE resume_id = ? AND user_id = ? "
                "ORDER BY id DESC LIMIT 1",
                (resume_id, user["id"]),
            ).fetchone()
            parsed = loads(row["parsed_json"], {}) or {}
            computed = diagnose_resume(
                parsed,
                row["content_text"],
                (screening["jd_text"] if screening else "") or "",
                language=lang,
            )
            return {
                "id": analysis["id"],
                "resume_id": resume_id,
                "overall_score": computed["overall_score"],
                "dimensions": computed["dimensions"],
                "dimension_labels": computed["dimension_labels"],
                "strengths": computed["strengths"],
                "weaknesses": computed["weaknesses"],
                "highlights": computed["highlights"],
                "summary": computed["summary"],
                "engine": computed["engine"],
                "created_at": analysis["created_at"],
            }
    return _analysis_payload(analysis)


@router.delete("/{resume_id}")
def delete_resume(resume_id: int, user: dict = Depends(current_user)):
    with db_session() as conn:
        row = conn.execute(
            "SELECT id FROM resumes WHERE id = ? AND user_id = ?",
            (resume_id, user["id"]),
        ).fetchone()
        if not row:
            return error_response("NOT_FOUND", "简历不存在", 404)
        interview_ids = [
            item["id"]
            for item in conn.execute(
                "SELECT id FROM interviews WHERE resume_id = ? AND user_id = ?",
                (resume_id, user["id"]),
            ).fetchall()
        ]
        purge_interviews(conn, interview_ids)
        conn.execute(
            "DELETE FROM screenings WHERE resume_id = ? AND user_id = ?",
            (resume_id, user["id"]),
        )
        conn.execute(
            "DELETE FROM resume_analysis WHERE resume_id = ? AND user_id = ?",
            (resume_id, user["id"]),
        )
        conn.execute(
            "DELETE FROM resumes WHERE id = ? AND user_id = ?",
            (resume_id, user["id"]),
        )
    return Response(status_code=204)
