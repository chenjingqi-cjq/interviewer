"""接口耗时与慢 SQL 采样：只保留内存环形样本，不写库、不增加请求链路 IO。

用途：运营后台「系统运维」页展示最近最慢的几个接口与慢 SQL 摘要。
样本上限固定，按路由归一化（数字段替换为 {id}），避免把 /api/interviews/12 和
/api/interviews/13 记成两条。
"""

from __future__ import annotations

import math
import re
import threading
import time
from collections import defaultdict, deque

_MAX_SAMPLES = 200
_MAX_SLOW_SQL = 50
_SLOW_SQL_MS = 300.0
_IGNORED_PREFIXES = (
    "/assets/",
    "/v2/assets/",
    "/api/admin/metrics/latency",
    "/favicon",
)
_ROUTE_ID = re.compile(r"/\d+(?=/|$)")
_SPACE = re.compile(r"\s+")

_LOCK = threading.Lock()
_ROUTES: dict[str, deque] = defaultdict(lambda: deque(maxlen=_MAX_SAMPLES))
_SLOW_SQL: deque = deque(maxlen=_MAX_SLOW_SQL)


def normalize_path(path: str) -> str:
    return _ROUTE_ID.sub("/{id}", path or "/")


def record_request(path: str, method: str, duration_ms: float) -> None:
    if not path or path.startswith(_IGNORED_PREFIXES):
        return
    key = f"{method.upper()} {normalize_path(path)}"
    with _LOCK:
        _ROUTES[key].append(float(duration_ms))


def record_sql(sql: str, duration_ms: float) -> None:
    """只记录超过阈值的语句摘要，去掉换行与多余空白。"""
    if duration_ms < _SLOW_SQL_MS:
        return
    summary = _SPACE.sub(" ", str(sql or "")).strip()[:160]
    with _LOCK:
        _SLOW_SQL.append(
            {
                "sql": summary,
                "ms": round(float(duration_ms), 1),
                "at": time.strftime("%Y-%m-%d %H:%M:%S"),
            }
        )


def _percentile(values: list[float], ratio: float) -> float:
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil(ratio * len(ordered)) - 1))
    return ordered[index]


def snapshot(top: int = 8) -> dict:
    with _LOCK:
        route_items = {key: list(samples) for key, samples in _ROUTES.items()}
        slow_sql = list(_SLOW_SQL)
    items = []
    for key, samples in route_items.items():
        if not samples:
            continue
        items.append(
            {
                "route": key,
                "count": len(samples),
                "avg_ms": round(sum(samples) / len(samples), 1),
                "p50_ms": round(_percentile(samples, 0.5), 1),
                "p95_ms": round(_percentile(samples, 0.95), 1),
                "max_ms": round(max(samples), 1),
            }
        )
    items.sort(key=lambda item: item["p95_ms"], reverse=True)
    slow_sql.sort(key=lambda item: item["ms"], reverse=True)
    return {
        "routes": items[: max(1, int(top))],
        "slow_sql": slow_sql[:10],
        "slow_sql_threshold_ms": _SLOW_SQL_MS,
        "sample_limit": _MAX_SAMPLES,
    }
