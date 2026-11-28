"""岗位方向（domain）识别：区分 IT 类与水生医学类，用于题库隔离。"""

from __future__ import annotations

DOMAIN_IT = "it"
DOMAIN_AQUATIC = "aquatic"

# 命中任一关键词即视为水生医学 / 水产方向。
_AQUATIC_KEYWORDS = (
    "水生", "水产", "水族", "鱼类", "鱼病", "渔业", "海洋生物",
    "虾", "蟹", "贝类", "藻类", "养殖", "育苗", "饲料", "水质",
    "病原", "检疫", "检验检疫", "渔药", "兽药", "疫苗", "病理",
    "水生动物", "增殖放流", "水产品",
)

_DOMAIN_LABELS = {
    DOMAIN_IT: "IT类",
    DOMAIN_AQUATIC: "水生医学类",
}


def normalize_domain(value: str) -> str:
    """把外部输入（CSV 列、表单）里的方向写法收敛成 it / aquatic，识别不了按 IT 处理。"""
    text = (value or "").strip().lower()
    for code, label in _DOMAIN_LABELS.items():
        if text in (code, label.lower()):
            return code
    return DOMAIN_IT


def detect_domain(job_title: str, jd_text: str = "") -> str:
    """根据岗位名称与 JD 文本识别岗位方向，默认返回 it。"""
    text = f"{job_title or ''}\n{jd_text or ''}".lower()
    if any(keyword in text for keyword in _AQUATIC_KEYWORDS):
        return DOMAIN_AQUATIC
    return DOMAIN_IT


def domain_label(domain: str) -> str:
    """返回岗位方向的中文标签。"""
    return _DOMAIN_LABELS.get(domain or DOMAIN_IT, _DOMAIN_LABELS[DOMAIN_IT])
