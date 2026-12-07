"""服务端语音识别适配层（P1）。

当前采用「端点后整段转写」：客户端在静音后发送 turn.end，服务端把本轮 PCM
封装成 WAV 调 ASR。接口保留 AsrResult.segments，后续接入厂商流式 ASR 时可直接
下发 asr.partial，不需要改 WebSocket 协议。

环境变量：
    ASR_PROVIDER=mock|openai|none     默认 none（提示客户端降级到浏览器识别）
    ASR_BASE_URL / ASR_API_KEY / ASR_MODEL
    ASR_MOCK_TEXT                      mock 模式返回的固定文本
"""
from __future__ import annotations

import io
import os
import wave
from dataclasses import dataclass, field

DEFAULT_OPENAI_BASE = "https://api.openai.com/v1"
DEFAULT_MODEL = "whisper-1"


class AsrUnavailable(Exception):
    """未配置 ASR 或调用失败；调用方应降级到浏览器识别。"""


@dataclass
class AsrResult:
    text: str
    engine: str = "asr"
    segments: list[dict] = field(default_factory=list)


def provider() -> str:
    return (os.getenv("ASR_PROVIDER") or "none").strip().lower()


def is_configured() -> bool:
    return provider() not in {"", "none", "off", "disabled"}


def _base_url() -> str:
    return (
        os.getenv("ASR_BASE_URL")
        or os.getenv("LLM_BASE_URL")
        or DEFAULT_OPENAI_BASE
    ).strip().rstrip("/")


def _api_key() -> str:
    return (os.getenv("ASR_API_KEY") or os.getenv("LLM_API_KEY") or "").strip()


def _mock_text() -> str:
    return (os.getenv("ASR_MOCK_TEXT") or "这是服务端语音识别的模拟结果。").strip()


def _pcm_to_wav(pcm: bytes, sample_rate: int) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm)
    return buffer.getvalue()


def transcribe_pcm(pcm: bytes, sample_rate: int = 16000) -> AsrResult:
    """把 16bit 单声道 PCM 转成文本；失败统一抛 AsrUnavailable。"""
    if not pcm:
        return AsrResult(text="", engine="empty")
    rate = sample_rate if 8000 <= sample_rate <= 48000 else 16000
    mode = provider()
    if mode in {"mock", "test"}:
        return AsrResult(text=_mock_text(), engine="mock")
    if mode in {"openai", "whisper"}:
        return _openai_transcribe(pcm, rate)
    raise AsrUnavailable("missing_ASR_PROVIDER")


def _openai_transcribe(pcm: bytes, sample_rate: int) -> AsrResult:
    base = _base_url()
    key = _api_key()
    local = "127.0.0.1" in base or "localhost" in base
    if not key and not local:
        raise AsrUnavailable("missing_ASR_API_KEY")
    try:
        import requests
    except ImportError as exc:  # pragma: no cover - 依赖缺失时给出明确降级原因
        raise AsrUnavailable("requests_not_installed") from exc

    try:
        timeout = float(os.getenv("ASR_TIMEOUT_SECONDS") or "60")
    except ValueError:
        timeout = 60.0
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    files = {"file": ("answer.wav", _pcm_to_wav(pcm, sample_rate), "audio/wav")}
    data = {
        "model": (os.getenv("ASR_MODEL") or DEFAULT_MODEL).strip(),
        "language": (os.getenv("ASR_LANGUAGE") or "zh").strip(),
        "response_format": "json",
    }
    try:
        response = requests.post(
            f"{base}/audio/transcriptions",
            headers=headers,
            files=files,
            data=data,
            timeout=timeout,
        )
        response.raise_for_status()
        payload = response.json()
    except requests.RequestException as exc:
        raise AsrUnavailable(f"asr_request_failed:{exc.__class__.__name__}") from exc
    except ValueError as exc:
        raise AsrUnavailable("asr_invalid_json") from exc

    text = payload.get("text") if isinstance(payload, dict) else ""
    if not isinstance(text, str):
        text = ""
    return AsrResult(text=text.strip(), engine="openai")
