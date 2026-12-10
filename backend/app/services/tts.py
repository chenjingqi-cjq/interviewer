"""服务端语音合成（TTS）适配层。

设计目标与 asr.py 保持一致：未配置时不阻塞业务，调用方按 TtsUnavailable 降级。
默认关闭（TTS_PROVIDER=none）；配置后前端优先使用服务端音频，失败再回退浏览器播报。

环境变量：
    TTS_PROVIDER=none|edge|azure|openai|mock
    TTS_DEFAULT_VOICE                   可选，覆盖默认音色
    TTS_TIMEOUT_SECONDS=15
    TTS_MAX_CHARS=300
    TTS_CACHE_DIR=./data/tts_cache
    TTS_VOICE_FEMALE_WARM / FEMALE_BRIGHT / MALE_CALM / MALE_ENERGETIC
  azure:
    TTS_AZURE_KEY / TTS_AZURE_REGION / TTS_AZURE_ENDPOINT
  openai（含兼容网关，也可承接火山/阿里/腾讯的兼容端点）:
    TTS_BASE_URL / TTS_API_KEY / TTS_MODEL=tts-1
"""
from __future__ import annotations

import hashlib
import io
import os
import wave
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_CACHE_DIR = BACKEND_DIR / "data" / "tts_cache"
DEFAULT_MAX_CHARS = 300
DEFAULT_TIMEOUT = 15.0

# 存储用的四个音色键 → 各 provider 的默认音色。
EDGE_VOICES = {
    "female_warm": "zh-CN-XiaoxiaoNeural",
    "female_bright": "zh-CN-XiaoyiNeural",
    "male_calm": "zh-CN-YunxiNeural",
    "male_energetic": "zh-CN-YunjianNeural",
    "female_en": "en-US-JennyNeural",
}
AZURE_VOICES = dict(EDGE_VOICES)
OPENAI_VOICES = {
    "female_warm": "nova",
    "female_bright": "shimmer",
    "male_calm": "onyx",
    "male_energetic": "echo",
    "female_en": "shimmer",
}
EDGE_VOICE_LABELS = {
    "zh-CN-XiaoxiaoNeural": ("晓晓 · 温和女声", "female"),
    "zh-CN-XiaoyiNeural": ("晓伊 · 明亮女声", "female"),
    "zh-CN-YunxiNeural": ("云希 · 沉稳男声", "male"),
    "zh-CN-YunjianNeural": ("云健 · 有力男声", "male"),
    "zh-CN-YunyangNeural": ("云扬 · 播音男声", "male"),
    "zh-CN-XiaochenNeural": ("晓辰 · 自然女声", "female"),
    "zh-CN-XiaohanNeural": ("晓涵 · 温柔女声", "female"),
    "en-US-JennyNeural": ("Jenny · 英文女声", "female"),
}
OPENAI_VOICE_LABELS = {
    "nova": ("Nova · 温和女声", "female"),
    "shimmer": ("Shimmer · 明亮女声", "female"),
    "onyx": ("Onyx · 沉稳男声", "male"),
    "echo": ("Echo · 有力男声", "male"),
    "alloy": ("Alloy · 中性声线", "neutral"),
}


class TtsUnavailable(Exception):
    """未配置 TTS、依赖缺失或厂商调用失败；调用方应降级到浏览器播报。"""


def provider() -> str:
    return (os.getenv("TTS_PROVIDER") or "none").strip().lower()


def is_configured() -> bool:
    return provider() not in {"", "none", "off", "disabled"}


def max_chars() -> int:
    try:
        return max(20, int(os.getenv("TTS_MAX_CHARS") or DEFAULT_MAX_CHARS))
    except ValueError:
        return DEFAULT_MAX_CHARS


def _timeout() -> float:
    try:
        return max(1.0, float(os.getenv("TTS_TIMEOUT_SECONDS") or DEFAULT_TIMEOUT))
    except ValueError:
        return DEFAULT_TIMEOUT


def _rate_value(rate) -> float:
    try:
        value = float(rate)
    except (TypeError, ValueError):
        value = 1.0
    return min(2.0, max(0.5, value))


def _rate_ssml(rate: float) -> str:
    return f"{int(round((rate - 1) * 100)):+d}%"


def _provider_voices() -> dict[str, str]:
    mode = provider()
    if mode in {"edge"}:
        return EDGE_VOICES
    if mode in {"azure"}:
        return AZURE_VOICES
    if mode in {"openai"}:
        return OPENAI_VOICES
    if mode in {"mock", "test"}:
        return {"female_warm": "mock-female", "female_bright": "mock-female", "male_calm": "mock-male", "male_energetic": "mock-male"}
    return {}


def _env_voice(profile: str) -> str:
    return (os.getenv(f"TTS_VOICE_{profile.upper()}") or "").strip()


def resolve_voice(voice: str | None) -> str:
    """voice 可以是存储音色键（female_warm）或具体音色 id。"""
    voices = _provider_voices()
    key = (voice or "").strip()
    if not key:
        key = (os.getenv("TTS_DEFAULT_VOICE") or "").strip() or voices.get("female_warm", "")
    if key in voices:
        return _env_voice(key) or voices[key]
    return key


def profile_map() -> dict[str, str]:
    return {profile: resolve_voice(profile) for profile in _provider_voices()}


def list_voices() -> list[dict]:
    mode = provider()
    if not is_configured():
        return []
    if mode in {"edge", "azure"}:
        labels = EDGE_VOICE_LABELS
        ids = list(EDGE_VOICES.values()) + ["zh-CN-YunyangNeural", "zh-CN-XiaochenNeural", "zh-CN-XiaohanNeural"]
    elif mode in {"openai"}:
        labels = OPENAI_VOICE_LABELS
        ids = list(OPENAI_VOICES.values()) + ["alloy"]
    else:
        labels = {}
        ids = list(_provider_voices().values())
    result = []
    seen = set()
    for voice_id in ids:
        if not voice_id or voice_id in seen:
            continue
        seen.add(voice_id)
        label, gender = labels.get(voice_id, (voice_id, "neutral"))
        lang = "en-US" if voice_id.lower().startswith("en-") else "zh-CN"
        result.append({"id": voice_id, "label": label, "gender": gender, "lang": lang})
    return result


def _cache_dir() -> Path:
    raw = (os.getenv("TTS_CACHE_DIR") or "").strip()
    path = Path(raw).expanduser() if raw else DEFAULT_CACHE_DIR
    if not path.is_absolute():
        path = BACKEND_DIR / path
    path.mkdir(parents=True, exist_ok=True)
    return path


def _prune(directory: Path, limit: int = 800) -> None:
    try:
        # mock/test 模式写 .wav，不能只清 .mp3，否则缓存目录会无限增长。
        files = sorted(
            (
                item
                for item in directory.iterdir()
                if item.suffix in {".mp3", ".wav"} and not item.name.startswith(".")
            ),
            key=lambda item: item.stat().st_mtime,
        )
        for item in files[: max(0, len(files) - limit)]:
            item.unlink(missing_ok=True)
    except OSError:
        pass


def synthesize_cached(text: str, voice: str | None = None, rate=1.0) -> tuple[bytes, str, bool]:
    """返回 (音频字节, MIME, 是否命中缓存)。"""
    body = (text or "").strip()
    if not body:
        raise TtsUnavailable("empty_text")
    mode = provider()
    if not is_configured():
        raise TtsUnavailable("missing_TTS_PROVIDER")
    # 缓存键必须覆盖完整文本：截断只影响合成长度，不能影响命中，否则长文本同前缀会串音。
    full_digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
    body = body[: max_chars()]
    rate_value = _rate_value(rate)
    voice_id = resolve_voice(voice)
    scope = "|".join(
        [
            mode,
            os.getenv("TTS_MODEL", ""),
            os.getenv("TTS_BASE_URL", ""),
            voice_id,
            f"{rate_value:.2f}",
            body,
            full_digest,
        ]
    )
    key = hashlib.sha256(scope.encode("utf-8")).hexdigest()
    suffix = ".wav" if mode in {"mock", "test"} else ".mp3"
    directory = _cache_dir()
    path = directory / f"{key}{suffix}"
    if path.exists() and path.stat().st_size > 0:
        return path.read_bytes(), _mime_for(suffix), True

    audio, mime = _synthesize(mode, body, voice_id, rate_value)
    if audio:
        # 先写临时文件再原子替换，避免并发请求读到写了一半的音频。
        temp_path = directory / f".{key}.{os.getpid()}.tmp"
        try:
            temp_path.write_bytes(audio)
            os.replace(temp_path, path)
            _prune(directory)
        except OSError:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass
    return audio, mime, False


def _mime_for(suffix: str) -> str:
    return "audio/wav" if suffix == ".wav" else "audio/mpeg"


def _synthesize(mode: str, text: str, voice: str, rate: float) -> tuple[bytes, str]:
    if mode in {"mock", "test"}:
        return _silence_wav(), "audio/wav"
    if mode == "edge":
        return _edge_synthesize(text, voice, rate)
    if mode == "azure":
        return _azure_synthesize(text, voice, rate)
    if mode in {"openai", "volcengine", "aliyun", "tencent"}:
        return _openai_synthesize(text, voice, rate)
    raise TtsUnavailable(f"unknown_provider:{mode}")


def _silence_wav(seconds: float = 0.3, sample_rate: int = 24000) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(b"\x00\x00" * int(sample_rate * seconds))
    return buffer.getvalue()


def _edge_synthesize(text: str, voice: str, rate: float) -> tuple[bytes, str]:
    try:
        import edge_tts
    except ImportError as exc:
        raise TtsUnavailable("edge_tts_not_installed") from exc

    async def run() -> bytes:
        communicate = edge_tts.Communicate(text, voice, rate=_rate_ssml(rate))
        buffer = bytearray()
        async for chunk in communicate.stream():
            if chunk.get("type") == "audio":
                buffer.extend(chunk.get("data") or b"")
        return bytes(buffer)

    try:
        import asyncio

        loop = asyncio.new_event_loop()
        try:
            audio = loop.run_until_complete(run())
        finally:
            loop.close()
    except Exception as exc:  # 网络/鉴权/音色不存在统一降级
        raise TtsUnavailable(f"edge_failed:{exc.__class__.__name__}:{exc}") from exc
    if not audio:
        raise TtsUnavailable("edge_empty_audio")
    return audio, "audio/mpeg"


def _azure_synthesize(text: str, voice: str, rate: float) -> tuple[bytes, str]:
    key = (os.getenv("TTS_AZURE_KEY") or "").strip()
    region = (os.getenv("TTS_AZURE_REGION") or "").strip()
    endpoint = (os.getenv("TTS_AZURE_ENDPOINT") or "").strip()
    if not endpoint:
        if not region:
            raise TtsUnavailable("missing_TTS_AZURE_REGION")
        endpoint = f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1"
    if not key:
        raise TtsUnavailable("missing_TTS_AZURE_KEY")
    try:
        import requests
    except ImportError as exc:
        raise TtsUnavailable("requests_not_installed") from exc
    from xml.sax.saxutils import escape

    ssml = (
        "<speak version='1.0' xml:lang='zh-CN'>"
        f"<voice name='{escape(voice)}'>"
        f"<prosody rate='{_rate_ssml(rate)}'>{escape(text)}</prosody>"
        "</voice></speak>"
    )
    headers = {
        "Ocp-Apim-Subscription-Key": key,
        "Content-Type": "application/ssml+xml",
        "X-Microsoft-OutputFormat": "audio-24khz-48kbitrate-mono-mp3",
        "User-Agent": "ai-interviewer",
    }
    try:
        response = requests.post(endpoint, headers=headers, data=ssml.encode("utf-8"), timeout=_timeout())
        response.raise_for_status()
    except requests.RequestException as exc:
        raise TtsUnavailable(f"azure_failed:{exc.__class__.__name__}") from exc
    return response.content, "audio/mpeg"


def _openai_synthesize(text: str, voice: str, rate: float) -> tuple[bytes, str]:
    base = (
        os.getenv("TTS_BASE_URL")
        or os.getenv("LLM_BASE_URL")
        or "https://api.openai.com/v1"
    ).strip().rstrip("/")
    key = (os.getenv("TTS_API_KEY") or os.getenv("LLM_API_KEY") or "").strip()
    local = "127.0.0.1" in base or "localhost" in base
    if not key and not local:
        raise TtsUnavailable("missing_TTS_API_KEY")
    try:
        import requests
    except ImportError as exc:
        raise TtsUnavailable("requests_not_installed") from exc
    payload = {
        "model": (os.getenv("TTS_MODEL") or "tts-1").strip(),
        "input": text,
        "voice": voice or "nova",
        "speed": _rate_value(rate),
        "response_format": "mp3",
    }
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    try:
        response = requests.post(f"{base}/audio/speech", json=payload, headers=headers, timeout=_timeout())
        response.raise_for_status()
    except requests.RequestException as exc:
        raise TtsUnavailable(f"openai_tts_failed:{exc.__class__.__name__}") from exc
    if not response.content:
        raise TtsUnavailable("openai_tts_empty")
    return response.content, "audio/mpeg"
