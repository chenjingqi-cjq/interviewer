"""公司面试官包：公开面经常见风格 + 技能重点，供出题与 Prompt 使用。

注意：这里是“参考画像”，不是公司官方面试标准；UI 必须标注。
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

DATA_PATH = Path(__file__).resolve().parents[1] / "data" / "company_packs.json"


@lru_cache(maxsize=1)
def _load() -> list[dict]:
    try:
        data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    return [item for item in data if isinstance(item, dict) and item.get("id")]


def list_packs() -> list[dict]:
    return [
        {
            "id": str(item["id"]),
            "name": str(item.get("name") or ""),
            "industry": str(item.get("industry") or ""),
            "style": str(item.get("style") or ""),
            "skills": [str(skill) for skill in (item.get("skills") or []) if skill],
        }
        for item in _load()
    ]


def get_pack(pack_id: str | None) -> dict | None:
    key = str(pack_id or "").strip()
    if not key:
        return None
    return next((item for item in list_packs() if item["id"] == key), None)
