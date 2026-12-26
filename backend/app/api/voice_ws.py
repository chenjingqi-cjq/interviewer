"""实时语音面试 WebSocket 网关（P1）。

链路：
    浏览器麦克风 →（PCM 分片或浏览器 ASR 文本）→ /api/voice/ws
      → 服务端 VAD/端点后 ASR（可降级浏览器识别）
      → LLM 流式生成 → llm.delta 逐段回推 → turn.complete

支持两种会话模式：
- chat：对话式追问（实时语音预览页）；
- ack：主面试流程中的即时确认，只回应不提问，避免与评分追问冲突。

配置 TTS 时按句合成并通过 tts.start / tts.delta / tts.end 下发音频；
评分与落库仍走现有 REST 接口，避免影响既有面试流程。
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
import threading
import time
from dataclasses import dataclass
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from ..db import db_session, loads
from ..services import ai_log, analytics, asr, llm, tts
from ..services.auth import resolve_session
from .auth import _legal_state, av_capture_revoked

router = APIRouter(tags=["voice"])
logger = logging.getLogger("app.voice_ws")

MAX_AUDIO_BYTES = 16 * 1024 * 1024
MAX_ANSWER_CHARS = 4000
START_TIMEOUT_SECONDS = 15


class VoiceError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class VoiceSession:
    interview_id: int | None
    question_index: int | None
    question: str
    job_title: str
    jd_text: str
    asr_mode: str
    sample_rate: int
    mode: str = "chat"  # chat：追问式对话；ack：只确认收到，不提问
    tts_voice: str = "female_warm"
    tts_rate: float = 1.0
    tts_enabled: bool = False
    user_id: int | None = None
    language: str = "zh"


def _int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _resolve_user(token: str) -> dict | None:
    if not token:
        return None
    with db_session() as conn:
        user = resolve_session(conn, token)
    return dict(user) if user is not None else None


def _voice_access_denial(user_id: int) -> tuple[str, str] | None:
    """WebSocket 也必须执行 HTTP 接口的用户协议与音视频授权门禁。"""
    with db_session() as conn:
        if not _legal_state(conn, user_id)["accepted"]:
            return "TERMS_REQUIRED", "请先阅读并同意《用户协议》与《隐私政策》"
        if av_capture_revoked(conn, user_id):
            return (
                "CONSENT_REVOKED",
                "已撤回音视频采集授权，无法继续使用语音面试",
            )
    return None


def _tts_rate(value: Any) -> float:
    try:
        rate = float(value)
    except (TypeError, ValueError):
        rate = 1.0
    return min(2.0, max(0.5, rate))


def _load_session(user: dict, payload: dict) -> VoiceSession:
    asr_mode = str(payload.get("asr_mode") or "browser").strip().lower()
    if asr_mode not in {"browser", "server"}:
        asr_mode = "browser"
    mode = str(payload.get("mode") or "chat").strip().lower()
    if mode not in {"chat", "ack"}:
        mode = "chat"
    sample_rate = _int(payload.get("sample_rate"), 16000)
    interview_id = _int(payload.get("interview_id"), 0)
    tts_voice = str(payload.get("tts_voice") or "female_warm").strip()[:40] or "female_warm"
    tts_rate = _tts_rate(payload.get("tts_rate"))
    tts_enabled = tts.is_configured()
    language = str(payload.get("language") or "").strip().lower()
    if language not in {"zh", "en", "bilingual"}:
        language = ""

    if interview_id:
        with db_session() as conn:
            interview = conn.execute(
                "SELECT * FROM interviews WHERE id = ? AND user_id = ?",
                (interview_id, user["id"]),
            ).fetchone()
            if interview is None:
                raise VoiceError("NOT_FOUND", "面试会话不存在")
            if interview["status"] != "ongoing":
                raise VoiceError("INTERVIEW_NOT_ACTIVE", "面试已结束或已过期")
            if not language:
                stored = loads(interview["settings_json"], {}) or {}
                language = str(stored.get("language") or "zh")
            idx = _int(payload.get("question_index"), int(interview["current_index"] or 1))
            question = conn.execute(
                "SELECT * FROM questions WHERE interview_id = ? AND idx = ?",
                (interview_id, idx),
            ).fetchone()
            if question is None:
                raise VoiceError("QUESTION_NOT_FOUND", "当前题目不存在")
            # 追问场景下客户端传入的题面比原题更准确，优先使用；仅用于提示词上下文。
            override = str(payload.get("question") or "").strip()[:500]
            return VoiceSession(
                interview_id=interview_id,
                question_index=idx,
                question=override or str(question["text"] or "").strip(),
                job_title=str(interview["job_title"] or "通用岗位").strip(),
                jd_text=str(interview["jd_text"] or "").strip(),
                asr_mode=asr_mode,
                sample_rate=sample_rate,
                mode=mode,
                tts_voice=tts_voice,
                tts_rate=tts_rate,
                tts_enabled=tts_enabled,
                user_id=user["id"],
                language=language or "zh",
            )

    topic = str(payload.get("topic") or "通用岗位").strip()[:80]
    question_text = str(payload.get("question") or "请先做一个简短的自我介绍。").strip()
    return VoiceSession(
        interview_id=None,
        question_index=None,
        question=question_text[:500] or "请先做一个简短的自我介绍。",
        job_title=topic or "通用岗位",
        jd_text="",
        asr_mode=asr_mode,
        sample_rate=sample_rate,
        mode=mode,
        tts_voice=tts_voice,
        tts_rate=tts_rate,
        tts_enabled=tts_enabled,
        user_id=user["id"],
        language=language or "zh",
    )


def _system_prompt(session: VoiceSession) -> str:
    jd = re.sub(r"\s+", " ", session.jd_text or "").strip()[:600]
    extra = f"岗位 JD 摘要：{jd}。" if jd else ""
    if str(session.language or "zh") != "zh":
        extra_en = f" Job description: {jd}." if jd else ""
        if session.mode == "ack":
            return (
                "You are a senior interviewer in a mock interview. "
                f"Role: {session.job_title or 'general role'}. "
                f"The candidate just answered: {session.question}.{extra_en} "
                "Reply in one short, natural English sentence confirming the key point you heard. "
                "Do not ask a question, do not score, do not give advice. Keep it under 25 words."
            )
        return (
            "You are a senior interviewer conducting a live voice interview. "
            f"Role: {session.job_title or 'general role'}. "
            f"Current question: {session.question}.{extra_en} "
            "Respond in natural spoken English: first confirm one useful point you heard, "
            "then ask one specific follow-up detail. No markdown, no lists, under 80 words."
        )
    if session.mode == "ack":
        # 主面试流程由服务端评分并生成追问，这里只做一句口语化确认，避免重复提问。
        return (
            "你是一名资深中文面试官，正在进行模拟面试。"
            f"岗位：{session.job_title or '通用岗位'}。"
            f"候选人刚回答了题目：{session.question}。{extra}"
            "请用一句口语化中文确认你听到的关键信息，表示已了解。"
            "不要提问、不要评价分数、不要给建议，30 字以内。"
        )
    return (
        "你是一名资深中文面试官，正在进行实时语音面试。"
        f"岗位：{session.job_title or '通用岗位'}。"
        f"当前题目：{session.question}。{extra}"
        "请用口语化中文回应候选人：先用一句话确认你听到的有效信息，"
        "再追问一个关键细节。不要使用 Markdown、列表或标题，控制在 120 字以内。"
    )


def _user_prompt(history: list[dict], answer: str) -> str:
    lines = [f"{item['role']}：{item['text']}" for item in history[-4:]]
    lines.append(f"候选人本轮回答：{answer}")
    return "\n".join(lines)


_STOP_TERMS = {
    "我们", "然后", "就是", "这个", "那个", "可以", "因为", "所以",
    "其实", "感觉", "当时", "然后我", "一个", "什么",
}


def _fallback_text(answer: str, language: str = "zh") -> str:
    body = re.sub(r"\s+", "", answer)
    if str(language or "zh") != "zh":
        if len(body) < 30:
            return (
                "That was quite brief. Lead with your conclusion, then add one concrete example: "
                "what you were responsible for, what you did, and what the result was."
            )
        return (
            "Thanks, I follow the main point. Could you be more specific about your own actions "
            "and the measurable result?"
        )
    if len(body) < 15:
        return "你的回答比较简短。可以先说结论，再补一个具体例子：你当时负责什么、怎么做的、结果如何？"
    terms = re.findall(r"[\u4e00-\u9fa5A-Za-z][\u4e00-\u9fa5A-Za-z0-9]{1,9}", answer)
    focus = next((term for term in terms if term not in _STOP_TERMS), "你的方案")
    return (
        f"你提到的「{focus}」我理解得差不多了。能再具体说说你个人负责的关键动作，"
        "以及最后的结果数据吗？"
    )


def _ack_fallback_text(answer: str, language: str = "zh") -> str:
    """ack 模式的本地兜底：只确认收到，不生成新问题。"""
    if str(language or "zh") != "zh":
        return "Got it, thank you. Let's continue."
    body = re.sub(r"\s+", "", answer)
    if len(body) < 10:
        return "好的，我了解你的意思，我们继续。"
    return "好的，我听到你的回答了，我们继续。"


def _fallback_chunks(answer: str, mode: str = "chat", language: str = "zh"):
    text = (
        _ack_fallback_text(answer, language)
        if mode == "ack"
        else _fallback_text(answer, language)
    )
    for index in range(0, len(text), 8):
        yield text[index : index + 8]


_SENTENCE_END = re.compile(r"[。！？!?；;\n]")


def _take_sentences(buffer: str, force: bool = False) -> tuple[list[str], str]:
    """按标点切句；长时间没有标点时先切一段，降低首音延迟。"""
    sentences: list[str] = []
    while True:
        match = _SENTENCE_END.search(buffer)
        if not match:
            break
        end = match.end()
        sentence = buffer[:end].strip()
        buffer = buffer[end:]
        if sentence:
            sentences.append(sentence)
    if force:
        rest = buffer.strip()
        if rest:
            sentences.append(rest)
        buffer = ""
    elif len(buffer) >= 80:
        sentences.append(buffer[:80].strip())
        buffer = buffer[80:]
    return sentences, buffer


async def _send(websocket: WebSocket, lock: asyncio.Lock, payload: dict) -> None:
    async with lock:
        await websocket.send_json(payload)


async def _iter_llm(system: str, user: str):
    """把同步的 LLM 流放进线程，避免阻塞事件循环。"""
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()
    stop = threading.Event()

    def worker() -> None:
        try:
            for delta in llm.stream_chat(system, user):
                if stop.is_set():
                    break
                loop.call_soon_threadsafe(queue.put_nowait, ("delta", delta))
        except Exception as exc:  # LLMFallback 与网络异常都交给调用方降级
            loop.call_soon_threadsafe(queue.put_nowait, ("error", exc))
        finally:
            loop.call_soon_threadsafe(queue.put_nowait, ("done", None))

    threading.Thread(target=worker, daemon=True).start()
    try:
        while True:
            kind, value = await queue.get()
            if kind == "done":
                break
            yield kind, value
    finally:
        stop.set()


def _log_turn(
    session: VoiceSession,
    answer: str,
    reply: str,
    engine: str,
    latency_ms: int,
) -> None:
    ai_log.log_ai_call(
        "voice_chat",
        model=llm.model_name() if engine.startswith("llm") else "fallback",
        input_summary=answer,
        output_summary=reply,
        latency_ms=latency_ms,
        status="success",
        interview_id=session.interview_id,
    )


async def _stream_turn(
    websocket: WebSocket,
    lock: asyncio.Lock,
    session: VoiceSession,
    state: dict,
    turn_id: str,
    answer: str,
) -> None:
    started = time.perf_counter()
    parts: list[str] = []
    engine = "mock" if llm.engine_name() == "mock" else "llm"
    tts_buffer = ""
    tts_seq = 0
    tts_started = False
    first_audio_ms: int | None = None
    await _send(websocket, lock, {"type": "turn.start", "turn_id": turn_id})

    # TTS 独立队列：文本 delta 先发，音频按句异步合成，避免阻塞主文本流。
    tts_queue: asyncio.Queue[str | None] = asyncio.Queue()

    async def tts_worker() -> None:
        nonlocal tts_seq, tts_started, first_audio_ms
        while True:
            sentence = await tts_queue.get()
            if sentence is None:
                break
            text = sentence.strip()
            if not text:
                continue
            try:
                audio, mime, _cached = await run_in_threadpool(
                    tts.synthesize_cached, text, session.tts_voice, session.tts_rate
                )
            except Exception:
                continue
            if not audio:
                continue
            if not tts_started:
                tts_started = True
                await _send(
                    websocket, lock,
                    {"type": "tts.start", "turn_id": turn_id, "mime": mime},
                )
            tts_seq += 1
            await _send(
                websocket, lock,
                {
                    "type": "tts.delta",
                    "turn_id": turn_id,
                    "seq": tts_seq,
                    "mime": mime,
                    "audio": base64.b64encode(audio).decode("ascii"),
                },
            )
            if first_audio_ms is None:
                first_audio_ms = int((time.perf_counter() - started) * 1000)
        if tts_started:
            await _send(websocket, lock, {"type": "tts.end", "turn_id": turn_id})

    tts_task = asyncio.create_task(tts_worker()) if session.tts_enabled else None

    async def push_delta(chunk: str) -> None:
        nonlocal tts_buffer
        parts.append(chunk)
        await _send(
            websocket, lock,
            {"type": "llm.delta", "turn_id": turn_id, "text": chunk},
        )
        if session.tts_enabled:
            tts_buffer += chunk
            sentences, tts_buffer = _take_sentences(tts_buffer)
            for sentence in sentences:
                tts_queue.put_nowait(sentence)

    try:
        try:
            async for kind, value in _iter_llm(
                _system_prompt(session), _user_prompt(state["history"], answer)
            ):
                if kind == "error":
                    raise value
                await push_delta(value)
        except llm.LLMFallback:
            engine = "fallback" if not parts else "llm_partial"
            if not parts:
                for chunk in _fallback_chunks(answer, session.mode, session.language):
                    await push_delta(chunk)
                    await asyncio.sleep(0.03)
        except Exception:
            engine = "fallback" if not parts else "llm_partial"
            if not parts:
                for chunk in _fallback_chunks(answer, session.mode, session.language):
                    await push_delta(chunk)
                    await asyncio.sleep(0.03)
    except asyncio.CancelledError:
        if tts_task is not None and not tts_task.done():
            tts_task.cancel()
        raise

    if tts_task is not None:
        if tts_buffer.strip():
            tts_queue.put_nowait(tts_buffer)
            tts_buffer = ""
        tts_queue.put_nowait(None)
        try:
            await tts_task
        except asyncio.CancelledError:
            raise
        except Exception:
            pass

    if first_audio_ms is not None and session.user_id:
        await run_in_threadpool(
            analytics.record_event,
            session.user_id,
            "voice_turn",
            {"first_audio_ms": first_audio_ms, "latency_ms": first_audio_ms},
            session.interview_id,
        )

    full = "".join(parts).strip()
    latency_ms = int((time.perf_counter() - started) * 1000)
    state["history"].extend(
        [
            {"role": "候选人", "text": answer},
            {"role": "面试官", "text": full},
        ]
    )
    del state["history"][:-6]
    state["last_engine"] = engine
    state["last_latency"] = latency_ms
    await _send(
        websocket, lock,
        {
            "type": "turn.complete",
            "turn_id": turn_id,
            "text": full,
            "engine": engine,
            "latency_ms": latency_ms,
        },
    )
    await run_in_threadpool(_log_turn, session, answer, full, engine, latency_ms)


async def _stream_server_turn(
    websocket: WebSocket,
    lock: asyncio.Lock,
    session: VoiceSession,
    state: dict,
    turn_id: str,
    pcm: bytes,
) -> None:
    """服务端 PCM 上行：先转写再流式回复；整个过程在后台任务中，不阻塞消息循环。"""
    try:
        result = await run_in_threadpool(asr.transcribe_pcm, pcm, session.sample_rate)
    except asr.AsrUnavailable:
        await _send(websocket, lock, {
            "type": "error", "code": "ASR_UNAVAILABLE",
            "message": "服务端语音识别不可用，请切换到浏览器识别",
            "fallback": "browser", "recoverable": True,
        })
        return
    except Exception:
        logger.exception("server_asr_failed")
        await _send(websocket, lock, {
            "type": "error", "code": "ASR_FAILED",
            "message": "语音识别失败，请再说一次", "recoverable": True,
        })
        return
    text = (result.text or "").strip()
    if not text:
        await _send(websocket, lock, {
            "type": "error", "code": "EMPTY_ANSWER",
            "message": "没有识别到回答，请再说一次", "recoverable": True,
        })
        return
    await _send(websocket, lock, {
        "type": "asr.final", "text": text,
        "engine": result.engine, "turn_id": turn_id,
    })
    await _stream_turn(websocket, lock, session, state, turn_id, text)


@router.websocket("/api/voice/ws")
async def voice_ws(websocket: WebSocket) -> None:
    # token 放在 WebSocket 子协议里，避免落在 URL / 访问日志中；保留旧 query 兼容不必要，
    # 前端已同步改为子协议携带。
    protocols = [
        item.strip()
        for item in (websocket.headers.get("sec-websocket-protocol") or "").split(",")
        if item.strip()
    ]
    token = ""
    for item in protocols:
        if item.startswith("bearer."):
            token = item[len("bearer."):]
            break
    await websocket.accept(
        subprotocol="teae-v1" if "teae-v1" in protocols else None
    )
    lock = asyncio.Lock()

    user = await run_in_threadpool(_resolve_user, token)
    if user is None:
        await _send(
            websocket, lock,
            {
                "type": "error",
                "code": "UNAUTHORIZED",
                "message": "登录已失效，请重新登录",
                "fatal": True,
            },
        )
        await websocket.close(code=4401)
        return

    denied = await run_in_threadpool(_voice_access_denial, int(user["id"]))
    if denied is not None:
        code, message = denied
        await _send(
            websocket, lock,
            {"type": "error", "code": code, "message": message, "fatal": True},
        )
        await websocket.close(code=4403)
        return

    try:
        first = await asyncio.wait_for(websocket.receive(), timeout=START_TIMEOUT_SECONDS)
    except asyncio.TimeoutError:
        await _send(websocket, lock, {
            "type": "error", "code": "START_TIMEOUT",
            "message": "等待 session.start 超时", "fatal": True,
        })
        await websocket.close(code=4408)
        return

    if first.get("type") == "websocket.disconnect":
        return
    raw_start = first.get("text") or ""
    try:
        start = json.loads(raw_start)
    except json.JSONDecodeError:
        start = {}
    if not isinstance(start, dict) or start.get("type") != "session.start":
        await _send(websocket, lock, {
            "type": "error", "code": "INVALID_START",
            "message": "首条消息必须是 session.start", "fatal": True,
        })
        await websocket.close(code=4400)
        return

    try:
        session = await run_in_threadpool(_load_session, user, start)
    except VoiceError as exc:
        await _send(websocket, lock, {
            "type": "error", "code": exc.code, "message": exc.message, "fatal": True,
        })
        await websocket.close(code=4404)
        return

    state: dict[str, Any] = {
        "task": None,
        "turn_id": None,
        "audio": bytearray(),
        "answer": "",
        "turn": 0,
        "history": [],
    }
    await _send(
        websocket, lock,
        {
            "type": "session.ready",
            "interview_id": session.interview_id,
            "question_index": session.question_index,
            "question": session.question,
            "job_title": session.job_title,
            "mode": session.mode,
            "asr_mode": session.asr_mode,
            "asr_provider": asr.provider(),
            "asr_available": asr.is_configured(),
            "tts_configured": session.tts_enabled,
            "tts_provider": tts.provider(),
            "llm_engine": llm.engine_name(),
        },
    )

    try:
        while True:
            message = await websocket.receive()
            if message.get("type") == "websocket.disconnect":
                break

            chunk = message.get("bytes")
            if chunk:
                if session.asr_mode != "server":
                    await _send(websocket, lock, {
                        "type": "error", "code": "ASR_MODE_MISMATCH",
                        "message": "当前会话使用浏览器识别，不接受音频分片",
                        "recoverable": True,
                    })
                    continue
                # 上一轮仍在转写/生成回复时丢弃新音频，避免两段回答混在一起。
                if state["task"] is not None and not state["task"].done():
                    continue
                if len(state["audio"]) + len(chunk) > MAX_AUDIO_BYTES:
                    state["audio"].clear()
                    await _send(websocket, lock, {
                        "type": "error", "code": "AUDIO_TOO_LARGE",
                        "message": "本轮音频过长，请缩短回答", "recoverable": True,
                    })
                    continue
                state["audio"].extend(chunk)
                continue

            raw = message.get("text") or ""
            if not raw:
                continue
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                await _send(websocket, lock, {
                    "type": "error", "code": "INVALID_JSON",
                    "message": "消息不是合法 JSON", "recoverable": True,
                })
                continue
            if not isinstance(data, dict):
                continue
            kind = data.get("type")

            if kind == "ping":
                await _send(websocket, lock, {"type": "pong"})
            elif kind == "asr.partial":
                text = str(data.get("text") or "").strip()[:1000]
                if text:
                    await _send(websocket, lock, {"type": "asr.partial", "text": text})
            elif kind == "asr.final":
                # 上一轮回复尚未结束时的迟到转写不属于新一轮，直接丢弃，避免串到下一题。
                task = state.get("task")
                if task is not None and not task.done():
                    continue
                text = str(data.get("text") or "").strip()[:MAX_ANSWER_CHARS]
                if text:
                    state["answer"] = (
                        f"{state['answer']} {text}".strip() if state["answer"] else text
                    )
                    await _send(websocket, lock, {
                        "type": "asr.final", "text": text, "turn_id": state["turn"] + 1,
                    })
            elif kind == "turn.end":
                task = state.get("task")
                if task is not None and not task.done():
                    await _send(websocket, lock, {
                        "type": "error", "code": "TURN_BUSY",
                        "message": "上一轮回复尚未结束，请先打断",
                        "recoverable": True,
                    })
                    continue
                answer = state["answer"].strip()
                if session.asr_mode == "server" and state["audio"]:
                    # 转写放到后台任务里：消息循环继续处理 interrupt/ping，用户能立即打断，
                    # 也不会在转写期间继续累积上一轮音频。
                    pcm = bytes(state["audio"])
                    state["audio"].clear()
                    state["answer"] = ""
                    state["turn"] += 1
                    turn_id = f"t{state['turn']}"
                    state["turn_id"] = turn_id
                    state["task"] = asyncio.create_task(
                        _stream_server_turn(
                            websocket, lock, session, state, turn_id, pcm
                        )
                    )
                    continue
                if not answer:
                    await _send(websocket, lock, {
                        "type": "error", "code": "EMPTY_ANSWER",
                        "message": "没有收到本轮回答", "recoverable": True,
                    })
                    continue
                state["answer"] = ""
                state["audio"].clear()
                state["turn"] += 1
                turn_id = f"t{state['turn']}"
                state["turn_id"] = turn_id
                state["task"] = asyncio.create_task(
                    _stream_turn(websocket, lock, session, state, turn_id, answer)
                )
            elif kind == "interrupt":
                task = state.get("task")
                if task is not None and not task.done():
                    task.cancel()
                    await _send(websocket, lock, {
                        "type": "turn.interrupted", "turn_id": state.get("turn_id"),
                    })
                else:
                    await _send(websocket, lock, {
                        "type": "turn.interrupted", "turn_id": None,
                    })
            elif kind == "session.end":
                break
            else:
                await _send(websocket, lock, {
                    "type": "error", "code": "UNKNOWN_EVENT",
                    "message": f"未知事件：{kind}", "recoverable": True,
                })
    except WebSocketDisconnect:
        pass
    finally:
        task = state.get("task")
        if task is not None and not task.done():
            task.cancel()
        try:
            await websocket.close()
        except Exception:
            pass
