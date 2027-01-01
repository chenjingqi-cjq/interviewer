"""系统参数：统一读写 sys_dicts 中 dict_type='setting' 的键值。

参数在运营后台「系统参数」页维护，并在注册、游客登录、面试创建等入口实时生效。
"""

from __future__ import annotations

from datetime import datetime

# 可在后台配置的参数清单：type 决定前端控件与后端校验方式。
SETTING_SPECS = (
    {
        "key": "allow_register",
        "label": "允许账号注册",
        "type": "bool",
        "default": "1",
        "description": "关闭后注册接口返回 REGISTER_DISABLED，已有账号不受影响。",
    },
    {
        "key": "allow_guest",
        "label": "允许游客体验",
        "type": "bool",
        "default": "1",
        "description": "关闭后游客登录接口返回 GUEST_DISABLED。",
    },
    {
        "key": "max_interviews_per_day",
        "label": "每人每日面试上限",
        "type": "int",
        "default": "10",
        "description": "单个用户 24 小时内可创建的面试场数，0 表示不限制。",
    },
    {
        "key": "guest_interview_limit",
        "label": "单个游客可体验场数",
        "type": "int",
        "default": "2",
        "description": "同一浏览器游客身份可创建的面试场数；退出后重新进入仍是同一个身份。",
    },
    {
        "key": "guest_ip_daily_limit",
        "label": "同网络每日游客身份上限",
        "type": "int",
        "default": "20",
        "description": "同一网络 24 小时内新建的游客身份上限，0 表示不限制；演示账号不受影响。",
    },
)

DEFAULT_SETTINGS = {spec["key"]: spec["default"] for spec in SETTING_SPECS}


def get_setting(conn, key: str, default: str | None = None) -> str:
    """读取参数值；未配置时回退到内置默认值。"""
    row = conn.execute(
        "SELECT value FROM sys_dicts "
        "WHERE dict_type = 'setting' AND dict_key = ? AND status = 'active'",
        (key,),
    ).fetchone()
    fallback = DEFAULT_SETTINGS.get(key, "" if default is None else default)
    if row is None:
        return fallback
    value = (row["value"] or "").strip()
    return value if value != "" else fallback


def as_bool(value: str, default: bool = True) -> bool:
    text = str(value or "").strip().lower()
    if text in ("1", "true", "yes", "on"):
        return True
    if text in ("0", "false", "no", "off"):
        return False
    return default


def as_int(value: str, default: int = 0) -> int:
    try:
        return int(str(value or "").strip())
    except (TypeError, ValueError):
        return default


def list_settings(conn) -> list[dict]:
    items = []
    for spec in SETTING_SPECS:
        items.append({**spec, "value": get_setting(conn, spec["key"])})
    return items


def normalize_value(spec: dict, raw) -> tuple[bool, str, str]:
    """校验并规范化参数值，返回 (是否合法, 规范化值, 错误信息)。"""
    if spec["type"] == "bool":
        text = "1" if as_bool(str(raw), default=True) else "0"
        return True, text, ""
    if spec["type"] == "int":
        if isinstance(raw, bool):
            return False, "", "需为非负整数"
        try:
            number = int(str(raw).strip())
        except (TypeError, ValueError):
            return False, "", "需为非负整数"
        if number < 0 or number > 1000:
            return False, "", "取值范围为 0-1000"
        return True, str(number), ""
    text = str(raw or "").strip()
    if len(text) > 200:
        return False, "", "长度不能超过 200 个字符"
    return True, text, ""


def save_settings(conn, values: dict) -> tuple[bool, dict, str]:
    """批量保存参数，返回 (是否成功, 最新参数, 错误信息)。"""
    normalized: dict[str, str] = {}
    for spec in SETTING_SPECS:
        key = spec["key"]
        if key not in values:
            continue
        ok, value, message = normalize_value(spec, values[key])
        if not ok:
            return False, {}, f"{spec['label']}{message}"
        normalized[key] = value
    if not normalized:
        return False, {}, "没有需要保存的参数"

    now = datetime.now().isoformat(timespec="seconds")
    for key, value in normalized.items():
        conn.execute(
            "INSERT INTO sys_dicts "
            "(dict_type, dict_key, label, value, sort, status, created_at) "
            "VALUES ('setting', ?, ?, ?, 0, 'active', ?) "
            "ON CONFLICT(dict_type, dict_key) DO UPDATE SET "
            "value = excluded.value, status = 'active'",
            (key, _label_of(key), value, now),
        )
    return True, {item["key"]: item["value"] for item in list_settings(conn)}, ""


def _label_of(key: str) -> str:
    for spec in SETTING_SPECS:
        if spec["key"] == key:
            return spec["label"]
    return key
