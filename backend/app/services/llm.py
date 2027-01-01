"""OpenAI 兼容 LLM 适配层；任何失败统一抛 LLMFallback 交由规则引擎降级。"""

from __future__ import annotations

import json
import logging
import os
import re
import socket
import time
import urllib.error
import urllib.request
from collections.abc import Iterator

from . import ai_log

logger = logging.getLogger("app.llm")

DEFAULT_BASE_URL = "https://api.openai.com/v1"
DEFAULT_MODEL = "gpt-4o-mini"
DEFAULT_TIMEOUT = 30.0
DEFAULT_STREAM_TIMEOUT = 60.0
DEFAULT_LOCAL_FT_BASE_URL = "http://127.0.0.1:8000/v1"
DEFAULT_LOCAL_FT_MODEL = "teae-interviewer-7b"

# 单次输出上限按环节控制，避免长回答挤占免费额度；LLM_MAX_TOKENS 可统一覆盖。
_STAGE_MAX_TOKENS = {
    "question_generation": 900,
    "answer_scoring": 700,
    "report_summary": 1400,
    "followup": 400,
    "screening": 700,
    "blueprint": 700,
    "diagnosis": 700,
    "ui_translation": 2600,
}
DEFAULT_MAX_TOKENS = 800
# 失败重试：只针对网络抖动与偶发非 JSON，最多一次，且重试超时更短，避免拖住作答节奏。
RETRY_BACKOFF_SECONDS = 0.6
DEFAULT_RETRY_TIMEOUT = 12.0
_RETRYABLE_REASONS = (
    "timeout",
    "network_error",
    "request_failed",
    "invalid_response",
    "empty_content",
    "invalid_json",
)


class LLMFallback(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def engine_mode() -> str:
    """引擎选择：teacher（默认，外部模型）或 local-ft（本地蒸馏模型）。"""
    return (os.getenv("LLM_ENGINE") or "teacher").strip().lower()


def is_local_ft() -> bool:
    return engine_mode() in {"local-ft", "local_ft", "localft"}


def local_ft_base_url() -> str:
    return (
        os.getenv("LOCAL_FT_BASE_URL")
        or os.getenv("LLM_BASE_URL")
        or DEFAULT_LOCAL_FT_BASE_URL
    ).strip().rstrip("/")


def local_ft_model() -> str:
    return (
        os.getenv("LOCAL_FT_MODEL")
        or os.getenv("LLM_MODEL")
        or DEFAULT_LOCAL_FT_MODEL
    ).strip()


def api_key() -> str:
    return (os.getenv("LLM_API_KEY") or "").strip()


def base_url() -> str:
    if is_local_ft():
        return local_ft_base_url()
    return (os.getenv("LLM_BASE_URL") or DEFAULT_BASE_URL).strip().rstrip("/")


def model_name() -> str:
    if is_local_ft():
        return local_ft_model()
    return (os.getenv("LLM_MODEL") or DEFAULT_MODEL).strip()


def timeout_seconds() -> float:
    try:
        value = float(os.getenv("LLM_TIMEOUT_SECONDS") or DEFAULT_TIMEOUT)
        return value if value > 0 else DEFAULT_TIMEOUT
    except ValueError:
        return DEFAULT_TIMEOUT


def stream_timeout_seconds() -> float:
    """流式接口相邻分片之间的最长等待；比普通请求宽，避免长回答被误杀。"""
    try:
        value = float(os.getenv("LLM_STREAM_TIMEOUT_SECONDS") or DEFAULT_STREAM_TIMEOUT)
        return value if value > 0 else DEFAULT_STREAM_TIMEOUT
    except ValueError:
        return DEFAULT_STREAM_TIMEOUT


def retry_timeout_seconds() -> float:
    """重试请求使用更短超时：失败已经花掉一次等待，第二次不应再拖满。"""
    try:
        value = float(os.getenv("LLM_RETRY_TIMEOUT_SECONDS") or DEFAULT_RETRY_TIMEOUT)
        return value if value > 0 else DEFAULT_RETRY_TIMEOUT
    except ValueError:
        return DEFAULT_RETRY_TIMEOUT


def json_mode_enabled() -> bool:
    """JSON 模式开关：默认开启，个别模型不支持时会被 400 自动降级。"""
    return (os.getenv("LLM_JSON_MODE") or "1").strip().lower() not in {"0", "false", "no"}


def max_tokens_for(stage: str) -> int:
    """按环节取输出上限；LLM_MAX_TOKENS 设置后统一覆盖。"""
    try:
        override = int(os.getenv("LLM_MAX_TOKENS") or 0)
    except ValueError:
        override = 0
    return override if override > 0 else _STAGE_MAX_TOKENS.get(stage, DEFAULT_MAX_TOKENS)


def _is_retryable(reason: str) -> bool:
    if reason.startswith("http_5"):
        return True
    return reason in _RETRYABLE_REASONS


def demo_mode() -> bool:
    """演示模式开关：DEMO_MODE 为 1/true/yes 时强制走规则引擎，无外网也能完成面试与报告。"""
    return (os.getenv("DEMO_MODE") or "").strip().lower() in {"1", "true", "yes"}


def is_enabled() -> bool:
    # 演示模式下一律视为未启用 LLM，由规则引擎兜底。
    if demo_mode():
        return False
    if is_local_ft():
        # 本地服务通常不校验密钥，只要配置了地址即可尝试调用。
        return bool(local_ft_base_url())
    return bool(api_key())


def engine_name() -> str:
    if engine_mode() in {"mock", "test"}:
        return "mock"
    if not is_enabled():
        return "fallback"
    return "local-ft" if is_local_ft() else "llm"


def log_fallback(stage: str, reason: str) -> None:
    logger.warning("llm_fallback stage=%s reason=%s", stage, reason)


def _mock_json(stage: str, system: str, user: str) -> dict:
    """离线 mock 引擎：按环节返回结构合法的确定性结果。

    只用于本地联调与评测，不产生外部请求；结果可复现，便于验证降级与标注链路。
    """
    is_en = "English" in (system or "")
    if stage == "question_generation":
        # 从「原题目」列表中提取题干，原样返回，等价于“不改写”。
        texts = re.findall(r"^\d+\.\s*\[[^\]]+\]\s*(.+)$", user or "", re.MULTILINE)
        return {"questions": [{"text": text.strip()} for text in texts if text.strip()]}
    if stage == "answer_scoring":
        answer = (user or "").split("候选人回答：")[-1] if "候选人回答：" in (user or "") else (user or "")
        if "Candidate answer:" in (user or ""):
            answer = (user or "").split("Candidate answer:")[-1]
        length = len(answer.strip())
        score = max(50, min(85, 58 + length // 60))
        if is_en:
            return {
                "score": score,
                "strengths": ["Answer covers the core question", "Structure is easy to follow"],
                "improvements": ["Add one quantified result", "Spell out your own action"],
                "follow_up": {"text": "Can you give a concrete number for the result?"},
            }
        return {
            "score": score,
            "strengths": ["回答了问题核心", "结构清楚，能顺着听下去"],
            "improvements": ["补一个量化结果", "把个人动作说具体"],
            "follow_up": {"text": "能具体说一个数字结果吗？"},
        }
    if stage == "report_summary":
        if is_en:
            return {
                "strengths": ["Answers stay on topic", "Most answers follow a clear structure"],
                "weaknesses": ["Quantified results are thin", "Some answers stop before the outcome"],
                "suggestions": ["Add one metric to each project story", "Rehearse a 90-second version of your strongest story"],
            }
        return {
            "strengths": ["回答基本切题", "多数题目结构清楚"],
            "weaknesses": ["量化结果偏少", "部分回答停在过程，没有说结果"],
            "suggestions": ["每个项目补一个数字结果", "把最强的一段经历压到 90 秒再练一遍"],
        }
    if stage == "screening":
        return {
            "score": 62,
            "matched_skills": [],
            "missing_skills": [],
            "risks": ["mock 引擎仅用于联调，匹配结果不代表真实评估"],
            "summary": "mock 引擎：结构可跑通，结论仅用于联调。",
            "verdict": "hold",
            "details": [
                {"name": "技能匹配", "score": 24, "max": 40, "note": "mock 预估值"},
                {"name": "经验匹配", "score": 16, "max": 25, "note": "mock 预估值"},
                {"name": "项目与成果", "score": 12, "max": 20, "note": "mock 预估值"},
                {"name": "教育与证书", "score": 6, "max": 10, "note": "mock 预估值"},
                {"name": "稳定性与表达", "score": 4, "max": 5, "note": "mock 预估值"},
            ],
        }
    return {}


def _extract_json(content: str) -> dict:
    text = content.strip()
    if text.startswith("```"):
        # 去掉常见的 markdown 代码围栏
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        raise LLMFallback("invalid_json")
    try:
        data = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        raise LLMFallback("invalid_json")
    if not isinstance(data, dict):
        raise LLMFallback("invalid_json")
    return data


# 调用方 stage 到审计 scene 的映射；未命中时沿用 stage 原值。
_STAGE_TO_SCENE = {
    "answer_scoring": "scoring",
    "question_generation": "question",
    "report_summary": "report",
    "screening": "screening",
    "blueprint": "blueprint",
    "followup": "followup",
    "diagnosis": "diagnosis",
}


def _scene_of(stage: str) -> str:
    return _STAGE_TO_SCENE.get(stage, stage or "unknown")


def _post_chat(payload: dict, timeout: float) -> tuple[str, int | None]:
    """单次 chat/completions 调用：返回正文与 token 用量，失败抛 LLMFallback。"""
    headers = {"Content-Type": "application/json"}
    key = api_key()
    if key:
        headers["Authorization"] = f"Bearer {key}"
    request = urllib.request.Request(
        f"{base_url()}/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        raise LLMFallback(f"http_{exc.code}")
    except (socket.timeout, TimeoutError):
        raise LLMFallback("timeout")
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", exc)
        if isinstance(reason, (socket.timeout, TimeoutError)):
            raise LLMFallback("timeout")
        raise LLMFallback("network_error")
    except Exception:
        raise LLMFallback("request_failed")

    try:
        data = json.loads(raw)
        content = data["choices"][0]["message"]["content"]
    except (json.JSONDecodeError, KeyError, IndexError, TypeError):
        raise LLMFallback("invalid_response")

    if isinstance(content, list):
        content = "".join(
            part.get("text", "") if isinstance(part, dict) else str(part) for part in content
        )
    if not isinstance(content, str) or not content.strip():
        raise LLMFallback("empty_content")

    usage = data.get("usage") if isinstance(data, dict) else None
    tokens = usage.get("total_tokens") if isinstance(usage, dict) else None
    if isinstance(tokens, bool) or not isinstance(tokens, int):
        tokens = None
    return content, tokens


def complete_json(
    system: str,
    user: str,
    schema_hint: str,
    stage: str = "llm",
    prompt_version: str = "",
    interview_id: int | None = None,
) -> dict:
    """调用 chat/completions 并解析为 JSON 对象；失败抛 LLMFallback。

    统一埋点：每次进入（含降级规则引擎）写一条 ai_call_logs，
    输入/输出摘要截断 200 字符，日志失败不影响主流程。
    """
    scene = _scene_of(stage)
    if engine_mode() in {"mock", "test"}:
        started = time.perf_counter()
        result = _mock_json(stage, system, user)
        ai_log.log_ai_call(
            scene,
            model="mock",
            prompt_version=prompt_version,
            input_summary=user,
            output_summary=json.dumps(result, ensure_ascii=False),
            latency_ms=int((time.perf_counter() - started) * 1000),
            status="success",
            interview_id=interview_id,
        )
        return result
    key = api_key()
    if demo_mode() or (not key and not is_local_ft()):
        ai_log.log_ai_call(
            scene,
            model="fallback",
            prompt_version=prompt_version,
            input_summary=user,
            output_summary="rule_engine",
            status="success",
            interview_id=interview_id,
        )
        # DEMO_MODE 必须在任何外呼前短路。之前只看是否配置了 Key，
        # 会在离线演示时仍发起三次请求，按超时预算卡住约一分钟。
        raise LLMFallback("demo_mode" if demo_mode() else "missing_LLM_API_KEY")

    payload = {
        "model": model_name(),
        "temperature": 0.2,
        "max_tokens": max_tokens_for(stage),
        "messages": [
            {"role": "system", "content": system},
            {
                "role": "user",
                "content": f"{user}\n\n请严格输出 JSON，结构要求：{schema_hint}\n不要输出 JSON 以外的任何内容。",
            },
        ],
    }
    # 首选 JSON 模式；模型不支持时 400 会自动去掉该参数重试，不影响主流程。
    json_payload = dict(payload)
    if json_mode_enabled() and not is_local_ft():
        json_payload["response_format"] = {"type": "json_object"}
    attempts = [
        (json_payload, timeout_seconds()),
        (payload, timeout_seconds()),
        (payload, retry_timeout_seconds()),
    ]
    started = time.perf_counter()
    total_tokens = 0
    last_reason = "request_failed"

    def _latency() -> int:
        return int((time.perf_counter() - started) * 1000)

    for index, (attempt_payload, attempt_timeout) in enumerate(attempts):
        if index:
            time.sleep(RETRY_BACKOFF_SECONDS)
        try:
            content, tokens = _post_chat(attempt_payload, attempt_timeout)
        except LLMFallback as exc:
            last_reason = exc.reason
            # 400 通常是不支持 response_format：直接换成普通请求，不算一次重试。
            if index == 0 and last_reason == "http_400":
                continue
            if index >= len(attempts) - 1 or not _is_retryable(last_reason):
                break
            continue
        if tokens:
            total_tokens += tokens
        try:
            result = _extract_json(content)
        except LLMFallback as exc:
            last_reason = exc.reason
            if index >= len(attempts) - 1:
                break
            continue
        ai_log.log_ai_call(
            scene,
            model=model_name(),
            prompt_version=prompt_version,
            input_summary=user,
            output_summary=content,
            latency_ms=_latency(),
            tokens=total_tokens or None,
            status="success",
            interview_id=interview_id,
        )
        return result

    ai_log.log_ai_call(
        scene,
        model=model_name(),
        prompt_version=prompt_version,
        input_summary=user,
        output_summary=last_reason,
        latency_ms=_latency(),
        tokens=total_tokens or None,
        status="failed",
        interview_id=interview_id,
    )
    raise LLMFallback(last_reason)


def _delta_content(obj: dict) -> str:
    """从流式 chunk 的 choices[0].delta 里取文本。"""
    try:
        choices = obj.get("choices") or []
        delta = choices[0].get("delta") or {}
        content = delta.get("content")
        if isinstance(content, list):
            return "".join(
                part.get("text", "") if isinstance(part, dict) else str(part)
                for part in content
            )
        return content if isinstance(content, str) else ""
    except (AttributeError, IndexError, TypeError):
        return ""


def _message_content(obj: dict) -> str:
    """兼容服务端忽略 stream 参数、直接返回整段 JSON 的情况。"""
    try:
        choices = obj.get("choices") or []
        content = (choices[0].get("message") or {}).get("content")
        if isinstance(content, list):
            return "".join(
                part.get("text", "") if isinstance(part, dict) else str(part)
                for part in content
            )
        return content if isinstance(content, str) else ""
    except (AttributeError, IndexError, TypeError):
        return ""


def stream_chat(
    system: str,
    user: str,
    *,
    temperature: float = 0.7,
) -> Iterator[str]:
    """流式返回 OpenAI 兼容 chat/completions 的文本增量。

    与 complete_json 共用 LLM_BASE_URL / LLM_MODEL / LLM_API_KEY 配置；
    不可用时抛 LLMFallback，由调用方降级为规则回复。
    `LLM_ENGINE=mock` 时输出固定分片，便于无外网环境验证 WebSocket 链路。
    """
    if engine_mode() in {"mock", "test"}:
        chunks = ("好的，", "我先确认一下：", "你提到的关键动作是", "什么？", "能再具体说说吗？")
        for chunk in chunks:
            time.sleep(0.12)
            yield chunk
        return
    if not is_enabled():
        raise LLMFallback("missing_LLM_API_KEY")

    payload = {
        "model": model_name(),
        "temperature": temperature,
        "stream": True,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    headers = {
        "Content-Type": "application/json",
        "Accept": "text/event-stream",
    }
    key = api_key()
    if key:
        headers["Authorization"] = f"Bearer {key}"
    request = urllib.request.Request(
        f"{base_url()}/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        response = urllib.request.urlopen(request, timeout=stream_timeout_seconds())
    except urllib.error.HTTPError as exc:
        raise LLMFallback(f"http_{exc.code}")
    except (socket.timeout, TimeoutError):
        raise LLMFallback("timeout")
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", exc)
        if isinstance(reason, (socket.timeout, TimeoutError)):
            raise LLMFallback("timeout")
        raise LLMFallback("network_error")
    except Exception:
        raise LLMFallback("request_failed")

    emitted = 0
    try:
        with response:
            for raw_line in response:
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                if line.startswith("data:"):
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        obj = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    delta = _delta_content(obj)
                    if delta:
                        emitted += 1
                        yield delta
                elif line.startswith("{"):
                    try:
                        obj = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    delta = _message_content(obj)
                    if delta:
                        emitted += 1
                        yield delta
    finally:
        try:
            response.close()
        except Exception:
            pass
    if emitted == 0:
        raise LLMFallback("empty_stream")
