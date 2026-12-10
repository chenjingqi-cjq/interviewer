"""第三方招聘 API 适配器：按约定 JSON 路径与字段映射拉取岗位。

未配置 API 凭据时会在管理端提示，不会静默使用示例数据。
"""

from __future__ import annotations

from ..url_guard import safe_get
from .base import NormalizedPosition
from .file_import import positions_from_rows


def _dig(payload, path: str):
    """按点号路径取嵌套字段，如 data.items。"""
    current = payload
    for part in (path or "").split("."):
        if not part:
            continue
        if isinstance(current, dict):
            current = current.get(part)
        elif isinstance(current, list) and part.isdigit():
            index = int(part)
            current = current[index] if 0 <= index < len(current) else None
        else:
            return None
    return current


def fetch_positions(
    url: str,
    api_key: str = "",
    items_path: str = "items",
    field_map: dict | None = None,
    limit: int = 100,
    timeout: int = 30,
) -> list[NormalizedPosition]:
    if not url:
        raise ValueError("请填写第三方 API 地址")
    headers = {"Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
        headers["X-API-Key"] = api_key
    response = safe_get(
        url,
        headers=headers,
        params={"limit": limit} if limit else None,
        timeout=timeout,
    )
    response.raise_for_status()
    payload = response.json()

    items = _dig(payload, items_path) if items_path else payload
    if isinstance(items, dict):
        for key in ("items", "data", "results", "jobs", "rows"):
            if isinstance(items.get(key), list):
                items = items[key]
                break
    if not isinstance(items, list):
        raise ValueError("第三方 API 返回结构中没有岗位数组，请检查 items_path")

    rows: list[dict] = []
    for raw in items[: int(limit or len(items))]:
        if not isinstance(raw, dict):
            continue
        if not field_map:
            rows.append(raw)
            continue
        row: dict[str, object] = {}
        for target, path in field_map.items():
            if not target:
                continue
            value = _dig(raw, str(path))
            if isinstance(value, list):
                value = ",".join(str(item) for item in value)
            row[target] = value
        rows.append(row)
    return positions_from_rows(rows, source="api")
