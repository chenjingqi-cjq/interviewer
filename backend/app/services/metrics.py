"""进程内运行指标：启动时间与近 24 小时错误计数。"""

from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta

_START_MONOTONIC = time.monotonic()
_LOCK = threading.Lock()
_ERROR_TIMESTAMPS: list[datetime] = []
_WINDOW = timedelta(hours=24)


def record_error() -> None:
    """记录一次服务端错误（仅保留最近 24 小时）。"""
    now = datetime.now()
    cutoff = now - _WINDOW
    with _LOCK:
        _ERROR_TIMESTAMPS.append(now)
        _ERROR_TIMESTAMPS[:] = [item for item in _ERROR_TIMESTAMPS if item >= cutoff]


def error_count_24h() -> int:
    cutoff = datetime.now() - _WINDOW
    with _LOCK:
        _ERROR_TIMESTAMPS[:] = [item for item in _ERROR_TIMESTAMPS if item >= cutoff]
        return len(_ERROR_TIMESTAMPS)


def uptime_seconds() -> int:
    return int(time.monotonic() - _START_MONOTONIC)
