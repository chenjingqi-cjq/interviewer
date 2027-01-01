"""批量简历筛选：批次创建、后台串行筛选、排行与 CSV 导出。"""

from __future__ import annotations

import csv
import io
import logging
import threading
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import Response

from ..db import db_session, dumps, loads
from ..models import error_response
from ..services.cascade import purge_interviews
from ..services.job_domain import detect_domain, domain_label
from ..services.resume_parser import MAX_FILE_SIZE, ResumeParseError, validate_and_extract
from ..services.screening import screen_resume
from .auth import current_user

router = APIRouter(prefix="/api/batches", tags=["batches"])
logger = logging.getLogger("app.batches")

MAX_BATCH_FILES = 20


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _batch_dict(row) -> dict:
    return {
        "id": row["id"],
        "job_title": row["job_title"],
        "jd_text": row["jd_text"],
        "domain": row["domain"] or "it",
        "domain_label": domain_label(row["domain"] or "it"),
        "status": row["status"],
        "total": row["total"],
        "finished_count": row["finished_count"],
        "pass_count": row["pass_count"],
        "hold_count": row["hold_count"],
        "reject_count": row["reject_count"],
        "engine": row["engine"],
        "created_at": row["created_at"],
        "finished_at": row["finished_at"],
    }


def _item_dict(row) -> dict:
    return {
        "id": row["id"],
        "batch_id": row["batch_id"],
        "resume_id": row["resume_id"],
        "filename": row["filename"],
        "status": row["status"],
        "score": row["score"],
        "verdict": row["verdict"],
        "summary": row["summary"],
        "screening_id": row["screening_id"],
        "error": row["error"],
        "created_at": row["created_at"],
    }


def _csv_safe(value) -> str:
    """Excel 打开 CSV 时，以公式字符开头的单元格可能被执行；前置单引号中和。"""
    text = "" if value is None else str(value)
    if text[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def _run_batch(batch_id: int) -> None:
    """后台线程：串行筛选批次内待处理简历。"""
    with db_session() as conn:
        batch = conn.execute(
            "SELECT * FROM batches WHERE id = ?", (batch_id,)
        ).fetchone()
        if not batch:
            return
        pending = conn.execute(
            "SELECT * FROM batch_items WHERE batch_id = ? AND status = 'pending' "
            "ORDER BY id",
            (batch_id,),
        ).fetchall()
        counts = {"pass": 0, "hold": 0, "reject": 0}
        finished = 0
        last_engine = batch["engine"]

        for item in pending:
            try:
                resume = conn.execute(
                    "SELECT * FROM resumes WHERE id = ? AND user_id = ?",
                    (item["resume_id"], batch["user_id"]),
                ).fetchone()
                if not resume:
                    raise ValueError("简历记录不存在")
                result = screen_resume(
                    {
                        "parsed": loads(resume["parsed_json"], {}) or {},
                        "content_text": resume["content_text"],
                    },
                    batch["jd_text"],
                    batch["job_title"],
                    batch["domain"] or "it",
                )
                cursor = conn.execute(
                    "INSERT INTO screenings (user_id, resume_id, job_title, jd_text, "
                    "score, matched_skills, missing_skills, risks, summary, verdict, "
                    "details_json, engine, created_at, domain) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        batch["user_id"],
                        item["resume_id"],
                        batch["job_title"],
                        batch["jd_text"],
                        result["score"],
                        dumps(result["matched_skills"]),
                        dumps(result["missing_skills"]),
                        dumps(result["risks"]),
                        result["summary"],
                        result["verdict"],
                        dumps(result["details"]),
                        result["engine"],
                        _now(),
                        batch["domain"] or "it",
                    ),
                )
                conn.execute(
                    "UPDATE batch_items SET status = 'done', score = ?, verdict = ?, "
                    "summary = ?, screening_id = ? WHERE id = ?",
                    (
                        result["score"],
                        result["verdict"],
                        result["summary"],
                        cursor.lastrowid,
                        item["id"],
                    ),
                )
                counts[result["verdict"]] = counts.get(result["verdict"], 0) + 1
                last_engine = result["engine"]
            except Exception as exc:  # noqa: BLE001 - 单份失败不中断批次
                conn.execute(
                    "UPDATE batch_items SET status = 'error', error = ? WHERE id = ?",
                    (str(exc)[:200], item["id"]),
                )
            finished += 1
            conn.execute(
                "UPDATE batches SET finished_count = ?, pass_count = ?, "
                "hold_count = ?, reject_count = ?, engine = ? WHERE id = ?",
                (
                    finished,
                    counts["pass"],
                    counts["hold"],
                    counts["reject"],
                    last_engine,
                    batch_id,
                ),
            )
            conn.commit()

        conn.execute(
            "UPDATE batches SET status = 'finished', finished_at = ? WHERE id = ?",
            (_now(), batch_id),
        )


def _process_batch(batch_id: int) -> None:
    """线程入口：任何未捕获异常都要把批次收敛为 finished，避免永久 running。"""
    try:
        _run_batch(batch_id)
    except Exception:
        logger.exception("batch_process_failed batch=%s", batch_id)
        try:
            with db_session() as conn:
                conn.execute(
                    "UPDATE batches SET status = 'finished', finished_at = ? "
                    "WHERE id = ? AND status = 'running'",
                    (_now(), batch_id),
                )
        except Exception:
            logger.exception("batch_status_recover_failed batch=%s", batch_id)


@router.post("")
def create_batch(
    files: list[UploadFile] = File(...),
    job_title: str = Form(""),
    jd_text: str = Form(""),
    user: dict = Depends(current_user),
):
    job_title = (job_title or "").strip()
    if not job_title:
        return error_response("JOB_TITLE_REQUIRED", "请选择或填写岗位名称", 422)
    jd_text = (jd_text or "").strip()
    if not jd_text:
        return error_response("JD_REQUIRED", "批量筛选需要岗位 JD，请先填写", 422)
    if not files or len(files) > MAX_BATCH_FILES:
        return error_response(
            "BATCH_SIZE_INVALID", f"一次请上传 1–{MAX_BATCH_FILES} 份简历", 422
        )

    domain = detect_domain(job_title, jd_text)
    created_at = _now()
    with db_session() as conn:
        cursor = conn.execute(
            "INSERT INTO batches (user_id, job_title, jd_text, domain, status, total, "
            "created_at) VALUES (?, ?, ?, ?, 'running', ?, ?)",
            (user["id"], job_title, jd_text, domain, len(files), created_at),
        )
        batch_id = cursor.lastrowid

        for upload in files:
            filename = upload.filename or "未命名"
            try:
                data = upload.file.read(MAX_FILE_SIZE + 1)
            finally:
                upload.file.close()
            if len(data) > MAX_FILE_SIZE:
                conn.execute(
                    "INSERT INTO batch_items (batch_id, resume_id, filename, status, "
                    "error, created_at) VALUES (?, NULL, ?, 'error', ?, ?)",
                    (batch_id, filename, "文件大小不能超过 5MB", created_at),
                )
                continue
            try:
                file_type, text, parsed = validate_and_extract(filename, data)
            except ResumeParseError as exc:
                conn.execute(
                    "INSERT INTO batch_items (batch_id, resume_id, filename, status, "
                    "error, created_at) VALUES (?, NULL, ?, 'error', ?, ?)",
                    (batch_id, filename, exc.message, created_at),
                )
                continue
            resume_cursor = conn.execute(
                "INSERT INTO resumes (user_id, filename, file_type, content_text, "
                "parsed_json, created_at, domain) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    user["id"],
                    filename,
                    file_type,
                    text,
                    dumps(parsed),
                    created_at,
                    domain,
                ),
            )
            conn.execute(
                "INSERT INTO batch_items (batch_id, resume_id, filename, status, "
                "created_at) VALUES (?, ?, ?, 'pending', ?)",
                (batch_id, resume_cursor.lastrowid, filename, created_at),
            )
        # 解析阶段即失败的计入完成数，避免进度永远不满。
        parse_failed = conn.execute(
            "SELECT COUNT(*) AS count FROM batch_items WHERE batch_id = ? AND "
            "status = 'error'",
            (batch_id,),
        ).fetchone()["count"]
        if parse_failed:
            conn.execute(
                "UPDATE batches SET finished_count = ? WHERE id = ?",
                (parse_failed, batch_id),
            )

    thread = threading.Thread(target=_process_batch, args=(batch_id,), daemon=True)
    thread.start()

    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM batches WHERE id = ?", (batch_id,)
        ).fetchone()
    return _batch_dict(row)


@router.get("")
def list_batches(user: dict = Depends(current_user)):
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM batches WHERE user_id = ? ORDER BY created_at DESC, id DESC",
            (user["id"],),
        ).fetchall()
    return {"items": [_batch_dict(row) for row in rows], "total": len(rows)}


@router.get("/{batch_id}")
def get_batch(batch_id: int, user: dict = Depends(current_user)):
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM batches WHERE id = ? AND user_id = ?",
            (batch_id, user["id"]),
        ).fetchone()
        if not row:
            return error_response("NOT_FOUND", "批次不存在", 404)
        items = conn.execute(
            "SELECT * FROM batch_items WHERE batch_id = ? ORDER BY "
            "CASE status WHEN 'done' THEN 0 WHEN 'pending' THEN 1 ELSE 2 END, "
            "score DESC, id ASC",
            (batch_id,),
        ).fetchall()
    data = _batch_dict(row)
    data["items"] = [_item_dict(item) for item in items]
    return data


@router.get("/{batch_id}/csv")
def export_batch_csv(batch_id: int, user: dict = Depends(current_user)):
    with db_session() as conn:
        batch = conn.execute(
            "SELECT * FROM batches WHERE id = ? AND user_id = ?",
            (batch_id, user["id"]),
        ).fetchone()
        if not batch:
            return error_response("NOT_FOUND", "批次不存在", 404)
        items = conn.execute(
            "SELECT * FROM batch_items WHERE batch_id = ? ORDER BY "
            "CASE status WHEN 'done' THEN 0 ELSE 1 END, score DESC, id ASC",
            (batch_id,),
        ).fetchall()
        # 一次取回本批次全部筛选结果，避免导出时每行新建连接（N+1）。
        screening_ids = [int(item["screening_id"]) for item in items if item["screening_id"]]
        screening_map = {}
        if screening_ids:
            placeholders = ",".join("?" for _ in screening_ids)
            screening_rows = conn.execute(
                "SELECT id, matched_skills, missing_skills FROM screenings "
                f"WHERE id IN ({placeholders})",
                screening_ids,
            ).fetchall()
            screening_map = {int(row["id"]): row for row in screening_rows}

    verdict_labels = {"pass": "通过", "hold": "待定", "reject": "不通过"}
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        ["排名", "文件名", "匹配分", "结论", "命中技能", "缺失技能", "一句话结论", "备注"]
    )
    rank = 0
    for item in items:
        matched = missing = ""
        screening = screening_map.get(int(item["screening_id"])) if item["screening_id"] else None
        if screening:
            matched = "、".join(loads(screening["matched_skills"], []) or [])
            missing = "、".join(loads(screening["missing_skills"], []) or [])
        if item["status"] == "done":
            rank += 1
        writer.writerow(
            [
                rank if item["status"] == "done" else "",
                _csv_safe(item["filename"]),
                item["score"] if item["score"] is not None else "",
                _csv_safe(verdict_labels.get(item["verdict"] or "", item["verdict"] or "")),
                _csv_safe(matched),
                _csv_safe(missing),
                _csv_safe(item["summary"]),
                _csv_safe(item["error"] or ""),
            ]
        )

    content = "﻿" + buffer.getvalue()  # 前置 BOM，保证 Excel 正确识别中文
    return Response(
        content=content.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="batch_{batch_id}_ranking.csv"'
        },
    )


@router.delete("/{batch_id}")
def delete_batch(batch_id: int, user: dict = Depends(current_user)):
    with db_session() as conn:
        batch = conn.execute(
            "SELECT * FROM batches WHERE id = ? AND user_id = ?",
            (batch_id, user["id"]),
        ).fetchone()
        if not batch:
            return error_response("NOT_FOUND", "批次不存在", 404)
        items = conn.execute(
            "SELECT resume_id FROM batch_items WHERE batch_id = ?", (batch_id,)
        ).fetchall()
        resume_ids = [item["resume_id"] for item in items if item["resume_id"]]
        for resume_id in resume_ids:
            interview_ids = [
                row["id"]
                for row in conn.execute(
                    "SELECT id FROM interviews WHERE resume_id = ?", (resume_id,)
                ).fetchall()
            ]
            purge_interviews(conn, interview_ids)
            conn.execute("DELETE FROM screenings WHERE resume_id = ?", (resume_id,))
            conn.execute("DELETE FROM resumes WHERE id = ?", (resume_id,))
        conn.execute("DELETE FROM batch_items WHERE batch_id = ?", (batch_id,))
        conn.execute("DELETE FROM batches WHERE id = ?", (batch_id,))
    return Response(status_code=204)
