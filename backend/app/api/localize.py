"""按需翻译英文模式下仍为中文的历史内容。

界面固定文案由前端词典与模板翻译；用户历史简历、旧题目、岗位库等数据
没有英文副本。英文模式看到这些数据时，前端把尚未翻译的可见文本批量交给
这里，由已配置的 LLM 译成英文，并在进程内缓存，避免同一内容反复计费。
"""

from __future__ import annotations

import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from ..models import error_response
from ..services import llm
from .auth import _ip_limited, optional_user

router = APIRouter(prefix="/api/i18n", tags=["i18n"])

_HAS_CJK = re.compile(r"[\u3400-\u9fff]")
_CJK_RUN = re.compile(r"[\u3400-\u9fff]+")
_MAX_TEXTS = 120
_MAX_TEXT_CHARS = 3000
_MAX_TOTAL_CHARS = 12000
_BATCH_CHARS = 600
_BATCH_ITEMS = 18

_CACHE_PATH = Path(__file__).resolve().parents[2] / "data" / "ui_translation_cache.json"


def _load_cache() -> dict[str, str]:
    try:
        data = json.loads(_CACHE_PATH.read_text(encoding="utf-8"))
        return {str(key): str(value) for key, value in data.items()}
    except Exception:  # noqa: BLE001 - 首次启动或缓存损坏时忽略
        return {}


_cache: dict[str, str] = _load_cache()
_cache_lock = threading.Lock()


def _save_cache() -> None:
    try:
        _CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        temporary = _CACHE_PATH.with_suffix(".tmp")
        temporary.write_text(json.dumps(_cache, ensure_ascii=False), encoding="utf-8")
        temporary.replace(_CACHE_PATH)
    except Exception:  # noqa: BLE001 - 缓存写失败不影响本次翻译
        pass


class TranslateRequest(BaseModel):
    texts: list[str] = Field(default_factory=list, max_length=_MAX_TEXTS)


_SYSTEM = (
    "You are a localization engine for a job-interview practice product. "
    "Translate every item in the user's JSON array from Simplified Chinese to "
    "natural, concise English for display. Return JSON exactly as "
    '{"translations": ["English text 0", "English text 1"]}. '
    "Return exactly one string per input item, in the same order. "
    "Translate fully: do not leave Chinese characters or Chinese punctuation "
    "in the output. Preserve numbers, technical terms, names, placeholders "
    "and meaning. Do not summarize, omit or add explanation. "
    "If an item is already English, return it unchanged. "
    "Quoted sentences are data to translate too."
)

_FRAGMENT_SYSTEM = (
    "Translate each Chinese word or phrase in the JSON array into concise English "
    "for display. Return JSON exactly as {\"translations\": [\"...\"]} with the "
    "same number of items and the same order. Translate every Chinese character; "
    "never copy a Chinese character into the output. Preserve technical terms."
)


def _batches(texts: list[str]) -> list[list[str]]:
    batches: list[list[str]] = []
    current: list[str] = []
    chars = 0
    for text in texts:
        size = len(text)
        if current and (chars + size > _BATCH_CHARS or len(current) >= _BATCH_ITEMS):
            batches.append(current)
            current = []
            chars = 0
        current.append(text)
        chars += size
    if current:
        batches.append(current)
    return batches


def _request_translations(texts: list[str], note: str = "") -> list[str]:
    user: dict = {"texts": texts}
    if note:
        user["note"] = note
    result = llm.complete_json(
        _SYSTEM,
        json.dumps(user, ensure_ascii=False),
        '{"translations": ["translated text for item 0", "..."]}',
        stage="ui_translation",
        prompt_version="ui-data-translation-v1",
    )
    values = result.get("translations")
    if not isinstance(values, list) or len(values) != len(texts):
        raise llm.LLMFallback("translation_count_mismatch")
    cleaned_values: list[str] = []
    for value in values:
        if not isinstance(value, str) or not value.strip():
            raise llm.LLMFallback("translation_empty")
        cleaned_values.append(value.strip())
    return cleaned_values


def _translate_chunk(texts: list[str]) -> dict[str, str]:
    values = _request_translations(texts)
    for _attempt in range(2):
        bad = [index for index, value in enumerate(values) if _HAS_CJK.search(value)]
        if not bad:
            return dict(zip(texts, values))
        retried = _request_translations(
            [texts[index] for index in bad],
            "Some Chinese characters remained in mixed-language phrases. "
            "Translate every Chinese word completely into English; no Chinese characters may remain.",
        )
        for index, value in zip(bad, retried):
            values[index] = value
    leftover = [value for value in values if _HAS_CJK.search(value)]
    if leftover:
        # 模型偶尔会把 “推送” 混在英文里；把残留中文片段单独翻译后回填。
        fragments = list(dict.fromkeys(
            fragment
            for value in leftover
            for fragment in _CJK_RUN.findall(value)
        ))
        result = llm.complete_json(
            _FRAGMENT_SYSTEM,
            json.dumps({"texts": fragments}, ensure_ascii=False),
            '{"translations": ["English for fragment 0", "..."]}',
            stage="ui_translation",
            prompt_version="ui-data-translation-v1",
        )
        replacements = result.get("translations")
        if (
            not isinstance(replacements, list)
            or len(replacements) != len(fragments)
            or any(not isinstance(item, str) or _HAS_CJK.search(item) for item in replacements)
        ):
            raise llm.LLMFallback("translation_still_chinese")
        for index, value in enumerate(values):
            if not _HAS_CJK.search(value):
                continue
            for fragment, replacement in zip(fragments, replacements):
                value = value.replace(fragment, replacement)
            values[index] = value
    if any(_HAS_CJK.search(value) for value in values):
        raise llm.LLMFallback("translation_still_chinese")
    return dict(zip(texts, values))


@router.post("/translate")
def translate_texts(payload: TranslateRequest, request: Request, user: dict | None = Depends(optional_user)):
    texts = [str(item or "").strip() for item in payload.texts]
    if not texts:
        return error_response("INVALID_ARGUMENT", "texts 不能为空", 422)
    if any(len(item) > _MAX_TEXT_CHARS for item in texts):
        return error_response("INVALID_ARGUMENT", "单条待翻译文本过长", 422)
    if sum(len(item) for item in texts) > _MAX_TOTAL_CHARS:
        return error_response("INVALID_ARGUMENT", "一次翻译的文本过长", 422)
    if not llm.is_enabled():
        return error_response("TRANSLATION_UNAVAILABLE", "翻译服务暂不可用", 503)

    with _cache_lock:
        missing = [text for text in texts if text and _HAS_CJK.search(text) and text not in _cache]
    unique_missing = list(dict.fromkeys(missing))
    # 缓存命中不触发 LLM，也不占限流额度；只有真正要产生费用的未命中请求才限流。
    if unique_missing:
        scope = f"i18n-translate:user:{user['id']}" if user else "i18n-translate:anon"
        limited = _ip_limited(request, scope, 12 if user else 3, 60)
        if limited is not None:
            return limited
    try:
        if unique_missing:
            batches = _batches(unique_missing)
            if len(batches) == 1:
                updates = _translate_chunk(batches[0])
                with _cache_lock:
                    _cache.update(updates)
                    _save_cache()
            else:
                # 小批次保证不被截断；并行 4 路把大报告的等待从分钟级降下来。
                with ThreadPoolExecutor(max_workers=min(4, len(batches))) as pool:
                    futures = [pool.submit(_translate_chunk, batch) for batch in batches]
                    for future in futures:
                        updates = future.result()
                        with _cache_lock:
                            _cache.update(updates)
                            _save_cache()
    except llm.LLMFallback:
        return error_response("TRANSLATION_UNAVAILABLE", "翻译服务暂不可用，请稍后再试", 503)
    except Exception:  # noqa: BLE001 - 翻译失败不能影响页面主体
        return error_response("TRANSLATION_UNAVAILABLE", "翻译服务暂不可用，请稍后再试", 503)

    with _cache_lock:
        return {
            "translations": [_cache.get(text, text) for text in texts],
        }
