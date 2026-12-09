"""服务端语音识别适配层（P1）。

当前采用「端点后整段转写」：客户端在静音后发送 turn.end，服务端把本轮 PCM
封装成 WAV 调 ASR。接口保留 AsrResult.segments，后续接入厂商流式 ASR 时可直接
下发 asr.partial，不需要改 WebSocket 协议。

环境变量：
    ASR_PROVIDER=mock|openai|vosk|none     默认 none（提示客户端降级到浏览器识别）
    ASR_BASE_URL / ASR_API_KEY / ASR_MODEL
    ASR_VOSK_MODEL_PATH                    vosk 本地模型目录
    ASR_MOCK_TEXT                          mock 模式返回的固定文本
"""
from __future__ import annotations

import io
import json
import os
import threading
import wave
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_OPENAI_BASE = "https://api.openai.com/v1"
DEFAULT_MODEL = "whisper-1"
DEFAULT_VOSK_MODEL = "vosk-model-small-cn-0.22"

_VOSK_MODEL = None
_VOSK_LOCK = threading.Lock()


class AsrUnavailable(Exception):
    """未配置 ASR 或调用失败；调用方应降级到浏览器识别。"""


@dataclass
class AsrResult:
    text: str
    engine: str = "asr"
    segments: list[dict] = field(default_factory=list)


def provider() -> str:
    return (os.getenv("ASR_PROVIDER") or "none").strip().lower()


def _vosk_model_path() -> Path:
    configured = (os.getenv("ASR_VOSK_MODEL_PATH") or "").strip()
    if configured:
        return Path(configured).expanduser()
    # backend/app/services/asr.py -> backend/models/<model>
    return Path(__file__).resolve().parents[2] / "models" / DEFAULT_VOSK_MODEL


def _vosk_available() -> bool:
    return _vosk_model_path().is_dir()


def is_configured() -> bool:
    mode = provider()
    if mode in {"", "none", "off", "disabled"}:
        return False
    if mode in {"vosk", "local"}:
        return _vosk_available()
    return True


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


def _wav_to_pcm(data: bytes) -> tuple[bytes, int]:
    """读取 16bit WAV，返回单声道 PCM 与采样率；立体声按均值混为单声道。"""
    try:
        with wave.open(io.BytesIO(data), "rb") as wf:
            channels = wf.getnchannels()
            width = wf.getsampwidth()
            rate = wf.getframerate()
            frames = wf.readframes(wf.getnframes())
    except (wave.Error, EOFError) as exc:
        raise AsrUnavailable("unsupported_audio_format") from exc
    if width != 2:
        raise AsrUnavailable("unsupported_audio_sample_width")
    if channels > 1:
        import array

        samples = array.array("h", frames)
        mono = array.array("h")
        for index in range(0, len(samples), channels):
            chunk = samples[index : index + channels]
            mono.append(int(sum(chunk) / len(chunk)))
        frames = mono.tobytes()
    return frames, rate


def _vosk_model():
    global _VOSK_MODEL
    if _VOSK_MODEL is None:
        path = _vosk_model_path()
        if not path.is_dir():
            raise AsrUnavailable("missing_vosk_model")
        try:
            from vosk import Model, SetLogLevel
        except ImportError as exc:  # pragma: no cover
            raise AsrUnavailable("vosk_not_installed") from exc
        with _VOSK_LOCK:
            if _VOSK_MODEL is None:
                SetLogLevel(-1)
                _VOSK_MODEL = Model(str(path))
    return _VOSK_MODEL


def _vosk_recognize(pcm: bytes, sample_rate: int) -> AsrResult:
    try:
        from vosk import KaldiRecognizer
    except ImportError as exc:  # pragma: no cover
        raise AsrUnavailable("vosk_not_installed") from exc
    model = _vosk_model()
    recognizer = KaldiRecognizer(model, sample_rate)
    recognizer.AcceptWaveform(pcm)
    payload = json.loads(recognizer.FinalResult() or "{}")
    text = payload.get("text") if isinstance(payload, dict) else ""
    return AsrResult(text=text.strip() if isinstance(text, str) else "", engine="vosk")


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
    if mode in {"vosk", "local"}:
        return _vosk_recognize(pcm, rate)
    raise AsrUnavailable("missing_ASR_PROVIDER")


def transcribe_file(
    data: bytes,
    filename: str = "answer.wav",
    content_type: str = "audio/wav",
) -> AsrResult:
    """把客户端上传的音频文件转成文本（REST 兜底链路）。

    OpenAI 兼容接口可以直接接收 wav/webm/mp3，无需服务端转码；
    vosk 本地模型只接受 WAV，前端录音已统一转成 16k 单声道 WAV。
    未配置或调用失败统一抛 AsrUnavailable，由调用方降级到文字作答。
    """
    if not data:
        return AsrResult(text="", engine="empty")
    mode = provider()
    if mode in {"mock", "test"}:
        return AsrResult(text=_mock_text(), engine="mock")
    if mode in {"openai", "whisper"}:
        return _openai_transcribe_file(data, filename, content_type)
    if mode in {"vosk", "local"}:
        pcm, rate = _wav_to_pcm(data)
        return _vosk_recognize(pcm, rate)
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


def _openai_transcribe_file(
    data: bytes, filename: str, content_type: str
) -> AsrResult:
    base = _base_url()
    key = _api_key()
    local = "127.0.0.1" in base or "localhost" in base
    if not key and not local:
        raise AsrUnavailable("missing_ASR_API_KEY")
    try:
        import requests
    except ImportError as exc:  # pragma: no cover
        raise AsrUnavailable("requests_not_installed") from exc

    try:
        timeout = float(os.getenv("ASR_TIMEOUT_SECONDS") or "60")
    except ValueError:
        timeout = 60.0
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    files = {
        "file": (
            filename or "answer.wav",
            data,
            content_type or "application/octet-stream",
        )
    }
    payload = {
        "model": (os.getenv("ASR_MODEL") or DEFAULT_MODEL).strip(),
        "language": (os.getenv("ASR_LANGUAGE") or "zh").strip(),
        "response_format": "json",
    }
    try:
        response = requests.post(
            f"{base}/audio/transcriptions",
            headers=headers,
            files=files,
            data=payload,
            timeout=timeout,
        )
        response.raise_for_status()
        body = response.json()
    except requests.RequestException as exc:
        raise AsrUnavailable(f"asr_request_failed:{exc.__class__.__name__}") from exc
    except ValueError as exc:
        raise AsrUnavailable("asr_invalid_json") from exc

    text = body.get("text") if isinstance(body, dict) else ""
    if not isinstance(text, str):
        text = ""
    return AsrResult(text=text.strip(), engine="openai")
