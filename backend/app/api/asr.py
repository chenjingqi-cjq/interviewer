"""服务端语音识别接口：为不支持浏览器语音识别的客户端提供录音转写兜底。

未配置 ASR_PROVIDER 时返回 503，前端据此降级为文字作答，不影响面试流程。
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, File, UploadFile
from starlette.concurrency import run_in_threadpool

from ..db import db_session
from ..models import error_response
from ..services import asr
from .auth import av_capture_revoked, current_user

router = APIRouter(prefix="/api/asr", tags=["asr"])
logger = logging.getLogger("app.asr")

MAX_AUDIO_BYTES = 10 * 1024 * 1024
ALLOWED_PREFIXES = ("audio/", "video/webm", "application/octet-stream")


@router.get("/status")
def asr_status():
    """返回服务端 ASR 是否可用，前端用它在语音与文字之间选择默认路径。

    该接口只暴露能力开关，不含凭据，允许未登录的候选端在开始页探测。
    """
    return {"provider": asr.provider(), "configured": asr.is_configured()}


@router.post("/transcribe")
async def transcribe(
    file: UploadFile = File(...),
    user: dict = Depends(current_user),
):
    """接收一段录音并返回文本；客户端负责在录音结束后调用一次。"""
    if not asr.is_configured():
        return error_response("ASR_UNAVAILABLE", "未配置语音识别服务", 503)
    with db_session() as conn:
        if av_capture_revoked(conn, user["id"]):
            return error_response(
                "CONSENT_REVOKED", "已撤回音视频采集授权，无法转写录音", 403
            )
    content_type = (file.content_type or "").strip().lower()
    if content_type and not content_type.startswith(ALLOWED_PREFIXES):
        return error_response("INVALID_AUDIO", "不支持的音频格式", 422)
    if file.size is not None and file.size > MAX_AUDIO_BYTES:
        return error_response("AUDIO_TOO_LARGE", "录音过长，请控制在 10MB 以内", 413)
    data = await file.read()
    if not data:
        return error_response("EMPTY_AUDIO", "录音内容为空，请重新录制", 422)
    if len(data) > MAX_AUDIO_BYTES:
        return error_response("AUDIO_TOO_LARGE", "录音过长，请控制在 10MB 以内", 413)
    try:
        result = await run_in_threadpool(
            asr.transcribe_file,
            data,
            file.filename or "answer.wav",
            content_type or "audio/wav",
        )
    except asr.AsrUnavailable as exc:
        logger.warning("asr_transcribe_failed provider=%s code=%s", asr.provider(), exc)
        return error_response("ASR_UNAVAILABLE", "语音识别暂不可用，请改用文字作答", 503)
    return {"text": result.text, "engine": result.engine}
