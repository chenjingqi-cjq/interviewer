"""面试作答录像的服务端存储与鉴权回放接口。

存储：本地文件系统 backend/data/recordings/{user_id}/{interview_id}_{question_index}.{ext}
元数据：recordings 表（db.py SCHEMA）。所有接口经 current_user 校验面试归属，避免越权。
"""

from __future__ import annotations

import secrets
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import StreamingResponse

from ..db import RECORDINGS_DIR, db_session, recording_file
from ..models import error_response
from .auth import av_capture_revoked, current_user

router = APIRouter(prefix="/api/interviews", tags=["interviews"])

# 单条录像上限，与前端 recordings.js MAX_RECORDING_SIZE 对齐。
MAX_RECORDING_SIZE = 20 * 1024 * 1024


def _ext_from_mime(mime: str) -> str:
    mime = (mime or "").lower()
    if "mp4" in mime:
        return "mp4"
    if "ogg" in mime:
        return "ogg"
    return "webm"


def _get_owned_interview(conn, interview_id: int, user_id: int):
    """返回面试行；不存在或不属于当前用户返回 None（统一 404，避免枚举）。"""
    return conn.execute(
        "SELECT id, user_id, status, question_total FROM interviews "
        "WHERE id = ? AND user_id = ?",
        (interview_id, user_id),
    ).fetchone()


def _recording_brief(row) -> dict:
    return {
        "question_index": row["question_index"],
        "mime": row["mime"],
        "size_bytes": row["size_bytes"],
        "duration": row["duration"],
        "created_at": row["created_at"],
    }


@router.post("/{interview_id}/recordings/{question_index}")
async def upload_recording(
    interview_id: int,
    question_index: int,
    file: UploadFile = File(...),
    duration: int = Form(0),
    transcript: str = Form(""),
    user: dict = Depends(current_user),
):
    """上传某题作答录像。重复上传同题覆盖旧文件。"""
    if question_index < 0:
        return error_response("INVALID_ARGUMENT", "题目序号无效", 422)
    with db_session() as conn:
        owned = _get_owned_interview(conn, interview_id, user["id"])
        if not owned:
            return error_response("NOT_FOUND", "面试不存在或无权访问", 404)
        if owned["status"] != "ongoing":
            # 面试结束后不允许再覆盖录像，避免报告里的回放被事后替换。
            return error_response("INTERVIEW_FINISHED", "面试已结束，无法再上传录像", 409)
        if av_capture_revoked(conn, user["id"]):
            return error_response(
                "CONSENT_REVOKED", "已撤回音视频采集授权，无法上传录像", 403
            )
        total = int(owned["question_total"] or 0)
        if total and question_index >= total:
            return error_response("INVALID_ARGUMENT", "题目序号超出本场范围", 422)

    duration = int(duration or 0)
    if duration < 0 or duration > 6 * 3600:
        return error_response("INVALID_ARGUMENT", "录像时长超出范围", 422)
    transcript = (transcript or "").strip()[:2000]

    if file.size is not None and file.size > MAX_RECORDING_SIZE:
        return error_response(
            "PAYLOAD_TOO_LARGE",
            f"录像超过 {MAX_RECORDING_SIZE // 1024 // 1024}MB 限制",
            413,
        )
    content = await file.read()
    if not content:
        return error_response("INVALID_ARGUMENT", "录像文件为空", 422)
    if len(content) > MAX_RECORDING_SIZE:
        return error_response(
            "PAYLOAD_TOO_LARGE",
            f"录像超过 {MAX_RECORDING_SIZE // 1024 // 1024}MB 限制",
            413,
        )

    mime = file.content_type or "video/webm"
    ext = _ext_from_mime(mime)
    user_dir = RECORDINGS_DIR / str(user["id"])
    user_dir.mkdir(parents=True, exist_ok=True)
    base = f"{interview_id}_{question_index}"
    final_path = user_dir / f"{base}.{ext}"
    stored_path = f"{user['id']}/{base}.{ext}"
    tmp_path = user_dir / f"{base}.{ext}.tmp.{secrets.token_hex(4)}"
    try:
        tmp_path.write_bytes(content)
        tmp_path.replace(final_path)  # 原子替换，避免半写文件被读到
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        return error_response("INTERNAL", "录像保存失败，请稍后重试", 500)

    now = datetime.now().isoformat(timespec="seconds")
    with db_session() as conn:
        # 落盘期间面试可能已被结束：写元数据前再校验一次，避免覆盖已结束场次。
        owned = _get_owned_interview(conn, interview_id, user["id"])
        if not owned or owned["status"] != "ongoing":
            final_path.unlink(missing_ok=True)
            return error_response(
                "INTERVIEW_FINISHED", "面试已结束，无法再上传录像", 409
            )
        if av_capture_revoked(conn, user["id"]):
            final_path.unlink(missing_ok=True)
            return error_response(
                "CONSENT_REVOKED", "已撤回音视频采集授权，无法上传录像", 403
            )
        old = conn.execute(
            "SELECT file_path FROM recordings WHERE interview_id = ? "
            "AND question_index = ?",
            (interview_id, question_index),
        ).fetchone()
        conn.execute(
            "INSERT INTO recordings (user_id, interview_id, question_index, file_path, "
            "mime, size_bytes, duration, transcript, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(interview_id, question_index) DO UPDATE SET "
            "file_path = excluded.file_path, mime = excluded.mime, "
            "size_bytes = excluded.size_bytes, duration = excluded.duration, "
            "transcript = excluded.transcript, updated_at = excluded.updated_at",
            (
                user["id"],
                interview_id,
                question_index,
                stored_path,
                mime,
                len(content),
                int(duration or 0),
                transcript or "",
                now,
                now,
            ),
        )
        conn.commit()
        # 换 MIME 重传会改变扩展名，旧文件已无引用，立即删除避免残留。
        if old is not None and old["file_path"] and old["file_path"] != stored_path:
            try:
                recording_file(old["file_path"]).unlink(missing_ok=True)
            except OSError:
                pass
        row = conn.execute(
            "SELECT * FROM recordings WHERE interview_id = ? AND question_index = ?",
            (interview_id, question_index),
        ).fetchone()
    return {"recording": _recording_brief(row)}


@router.get("/{interview_id}/recordings")
def list_recordings(interview_id: int, user: dict = Depends(current_user)):
    """列出某面试已上传的录像索引。"""
    with db_session() as conn:
        if not _get_owned_interview(conn, interview_id, user["id"]):
            return error_response("NOT_FOUND", "面试不存在或无权访问", 404)
        rows = conn.execute(
            "SELECT question_index, mime, size_bytes, duration, created_at "
            "FROM recordings WHERE interview_id = ? ORDER BY question_index",
            (interview_id,),
        ).fetchall()
    return {"items": [_recording_brief(r) for r in rows]}


def _iter_file(path: Path):
    with open(path, "rb") as f:
        yield from f


@router.get("/{interview_id}/recordings/{question_index}")
def play_recording(
    interview_id: int, question_index: int, user: dict = Depends(current_user)
):
    """鉴权回放：校验归属后流式返回录像文件，不暴露磁盘路径。"""
    with db_session() as conn:
        if not _get_owned_interview(conn, interview_id, user["id"]):
            return error_response("NOT_FOUND", "面试不存在或无权访问", 404)
        row = conn.execute(
            "SELECT file_path, mime FROM recordings "
            "WHERE interview_id = ? AND question_index = ?",
            (interview_id, question_index),
        ).fetchone()
    if not row:
        return error_response("NOT_FOUND", "该题录像不存在", 404)
    path = recording_file(row["file_path"])
    if not path.exists():
        return error_response("NOT_FOUND", "录像文件已丢失", 404)
    return StreamingResponse(_iter_file(path), media_type=row["mime"] or "video/webm")


@router.delete("/{interview_id}/recordings/{question_index}")
def delete_recording(
    interview_id: int, question_index: int, user: dict = Depends(current_user)
):
    """删除某题录像（文件 + 元数据）。"""
    with db_session() as conn:
        if not _get_owned_interview(conn, interview_id, user["id"]):
            return error_response("NOT_FOUND", "面试不存在或无权访问", 404)
        row = conn.execute(
            "SELECT file_path FROM recordings WHERE interview_id = ? AND question_index = ?",
            (interview_id, question_index),
        ).fetchone()
        if row:
            recording_file(row["file_path"]).unlink(missing_ok=True)
            conn.execute(
                "DELETE FROM recordings WHERE interview_id = ? AND question_index = ?",
                (interview_id, question_index),
            )
            conn.commit()
    return {"deleted": True}
