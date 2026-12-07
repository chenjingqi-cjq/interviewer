"""实时语音面试 WebSocket 网关（P1）。

链路：
    浏览器麦克风 →（PCM 分片或浏览器 ASR 文本）→ /api/voice/ws
      → 服务端 VAD/端点后 ASR（可降级浏览器识别）
      → LLM 流式生成 → llm.delta 逐段回推 → turn.complete

P1 只回推文本，不做 TTS；评分与落库仍走现有 REST 接口，避免影响既有面试流程。
"""
from __future__ import annotations

import asyncio
import json
import re
import threading
import time
from dataclasses import dataclass
from typing import Any

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from ..db import db_session
from ..services import ai_log, asr, llm
from ..services.auth import resolve_session

router = APIRouter(tags=["voice"])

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


def _load_session(user: dict, payload: dict) -> VoiceSession:
    asr_mode = str(payload.get("asr_mode") or "browser").strip().lower()
    if asr_mode not in {"browser", "server"}:
        asr_mode = "browser"
    sample_rate = _int(payload.get("sample_rate"), 16000)
    interview_id = _int(payload.get("interview_id"), 0)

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
            idx = _int(payload.get("question_index"), int(interview["current_index"] or 1))
            question = conn.execute(
                "SELECT * FROM questions WHERE interview_id = ? AND idx = ?",
                (interview_id, idx),
            ).fetchone()
            if question is None:
                raise VoiceError("QUESTION_NOT_FOUND", "当前题目不存在")
            return VoiceSession(
                interview_id=interview_id,
                question_index=idx,
                question=str(question["text"] or "").strip(),
                job_title=str(interview["job_title"] or "通用岗位").strip(),
                jd_text=str(interview["jd_text"] or "").strip(),
                asr_mode=asr_mode,
                sample_rate=sample_rate,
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
    )


def _system_prompt(session: VoiceSession) -> str:
    jd = re.sub(r"\s+", " ", session.jd_text or "").strip()[:600]
    extra = f"岗位 JD 摘要：{jd}。" if jd else ""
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


def _fallback_text(answer: str) -> str:
    body = re.sub(r"\s+", "", answer)
    if len(body) < 15:
        return "你的回答比较简短。可以先说结论，再补一个具体例子：你当时负责什么、怎么做的、结果如何？"
    terms = re.findall(r"[\u4e00-\u9fa5A-Za-z][\u4e00-\u9fa5A-Za-z0-9]{1,9}", answer)
    focus = next((term for term in terms if term not in _STOP_TERMS), "你的方案")
    return (
        f"你提到的「{focus}」我理解得差不多了。能再具体说说你个人负责的关键动作，"
        "以及最后的结果数据吗？"
    )


def _fallback_chunks(answer: str):
    text = _fallback_text(answer)
    for index in range(0, len(text), 8):
        yield text[index : index + 8]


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
    await _send(websocket, lock, {"type": "turn.start", "turn_id": turn_id})

    try:
        try:
            async for kind, value in _iter_llm(
                _system_prompt(session), _user_prompt(state["history"], answer)
            ):
                if kind == "error":
                    raise value
                parts.append(value)
                await _send(
                    websocket, lock,
                    {"type": "llm.delta", "turn_id": turn_id, "text": value},
                )
        except llm.LLMFallback:
            engine = "fallback" if not parts else "llm_partial"
            if not parts:
                for chunk in _fallback_chunks(answer):
                    parts.append(chunk)
                    await _send(
                        websocket, lock,
                        {"type": "llm.delta", "turn_id": turn_id, "text": chunk},
                    )
                    await asyncio.sleep(0.03)
        except Exception:
            engine = "fallback" if not parts else "llm_partial"
            if not parts:
                for chunk in _fallback_chunks(answer):
                    parts.append(chunk)
                    await _send(
                        websocket, lock,
                        {"type": "llm.delta", "turn_id": turn_id, "text": chunk},
                    )
                    await asyncio.sleep(0.03)
    except asyncio.CancelledError:
        raise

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


@router.websocket("/api/voice/ws")
async def voice_ws(websocket: WebSocket, token: str = Query(default="")) -> None:
    await websocket.accept()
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
            "asr_mode": session.asr_mode,
            "asr_provider": asr.provider(),
            "asr_available": asr.is_configured(),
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
                    pcm = bytes(state["audio"])
                    state["audio"].clear()
                    try:
                        result = await run_in_threadpool(
                            asr.transcribe_pcm, pcm, session.sample_rate
                        )
                    except asr.AsrUnavailable:
                        await _send(websocket, lock, {
                            "type": "error", "code": "ASR_UNAVAILABLE",
                            "message": "服务端语音识别不可用，请切换到浏览器识别",
                            "fallback": "browser", "recoverable": True,
                        })
                        continue
                    if result.text:
                        answer = result.text
                        await _send(websocket, lock, {
                            "type": "asr.final", "text": result.text,
                            "engine": result.engine, "turn_id": state["turn"] + 1,
                        })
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
