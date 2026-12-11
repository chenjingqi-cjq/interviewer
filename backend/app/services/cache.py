"""进程内只读缓存：短 TTL + 前缀失效。

只用于「读多写少、允许短暂陈旧」的公开数据（岗位筛选选项、联想词等）。
写操作完成后调用 invalidate 前缀，TTL 作为兜底，避免多进程部署下长期不一致。
"""

from __future__ import annotations

import threading
import time
from typing import Any

DEFAULT_TTL = 60.0

_STORE: dict[str, tuple[float, Any]] = {}
_LOCK = threading.Lock()


def get(key: str) -> Any | None:
    with _LOCK:
        entry = _STORE.get(key)
    if entry is None:
        return None
    expires_at, value = entry
    if expires_at <= time.time():
        with _LOCK:
            _STORE.pop(key, None)
        return None
    return value


def set(key: str, value: Any, ttl: float = DEFAULT_TTL) -> None:
    with _LOCK:
        _STORE[key] = (time.time() + ttl, value)


def invalidate(prefix: str = "") -> None:
    """删除指定前缀的缓存；空前缀清空全部。"""
    with _LOCK:
        keys = [key for key in _STORE if key.startswith(prefix)]
        for key in keys:
            _STORE.pop(key, None)
