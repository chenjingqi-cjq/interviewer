"""语音合成接口：音色列表与按句合成。

未配置 TTS_PROVIDER 时返回 503，前端据此保持浏览器播报，不影响面试流程。
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import BaseModel

from ..models import error_response
from ..services import tts
from .auth import current_user

router = APIRouter(prefix="/api/tts", tags=["tts"])
logger = logging.getLogger("app.tts")


class SynthesizeRequest(BaseModel):
    text: str = ""
    voice: str | None = None
    rate: float = 1.0


@router.get("/voices")
def list_voices(user: dict = Depends(current_user)):
    """返回当前服务端 TTS 的可用音色与四个存储音色的映射。"""
    return {
        "provider": tts.provider(),
        "configured": tts.is_configured(),
        "voices": tts.list_voices(),
        "profiles": tts.profile_map(),
        "max_chars": tts.max_chars(),
    }


@router.post("/synthesize")
def synthesize(payload: SynthesizeRequest, user: dict = Depends(current_user)):
    text = (payload.text or "").strip()
    if not text:
        return error_response("EMPTY_TEXT", "缺少要合成的文本", 422)
    if not tts.is_configured():
        return error_response("TTS_UNAVAILABLE", "未配置语音合成服务", 503)
    try:
        audio, mime, cached = tts.synthesize_cached(text, payload.voice, payload.rate)
    except tts.TtsUnavailable as exc:
        logger.warning("tts_synthesize_failed provider=%s code=%s", tts.provider(), exc)
        return error_response("TTS_UNAVAILABLE", "语音合成暂不可用，请稍后重试", 503)
    if not audio:
        return error_response("TTS_EMPTY", "语音合成返回空音频", 502)
    return Response(
        content=audio,
        media_type=mime,
        headers={
            "Cache-Control": "public, max-age=86400",
            "X-TTS-Provider": tts.provider(),
            "X-TTS-Cache": "hit" if cached else "miss",
        },
    )
