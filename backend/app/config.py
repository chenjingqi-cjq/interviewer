"""轻量配置加载：读取项目根与 backend 下的 .env，不覆盖已经存在的环境变量。

只做最简的 `KEY=VALUE` 解析，避免引入额外依赖；文件不存在时静默跳过。
"""

from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = Path(__file__).resolve().parents[1]
ENV_FILES = (PROJECT_ROOT / ".env", BACKEND_DIR / ".env")

DEFAULT_BASE_URL = "http://127.0.0.1:8010"


def _parse_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (FileNotFoundError, OSError):
        return values
    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        key, _, raw_value = line.partition("=")
        key = key.strip()
        if not key:
            continue
        value = raw_value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        values[key] = value
    return values


def load_env() -> None:
    """按「项目根 .env → backend/.env」顺序加载，后者覆盖前者；真实环境变量优先。"""
    merged: dict[str, str] = {}
    for path in ENV_FILES:
        merged.update(_parse_env_file(path))
    for key, value in merged.items():
        if key not in os.environ:
            os.environ[key] = value


def get_env(key: str, default: str = "") -> str:
    return (os.environ.get(key) or default).strip()


def app_base_url() -> str:
    """本服务对外地址，用于拼接微信回调与前端登录跳转。"""
    return get_env("APP_BASE_URL", DEFAULT_BASE_URL).rstrip("/")
