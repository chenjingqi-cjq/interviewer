"""岗位字段归一：城市、学历、经验与行业的统一写法。"""

from __future__ import annotations

import re

# 学历关键词按从高到低匹配，避免「大专以上」被误判成高中。
_EDUCATION_RULES = (
    ("博士", "博士"),
    ("硕士", "硕士"),
    ("研究生", "硕士"),
    ("本科", "本科"),
    ("大专", "大专"),
    ("专科", "大专"),
    ("中专", "中专"),
    ("中技", "中专"),
    ("高中", "高中"),
)

_EXP_RANGE = re.compile(r"(\d+)\s*(?:[-~至到]\s*(\d+))?\s*年")
_EXP_NONE_WORDS = ("应届", "无经验", "经验不限", "不限经验", "无需经验", "实习生")

# 岗位大类 → 统一行业名；按顺序匹配，命中即返回。
_INDUSTRY_RULES = (
    ("软件", "IT互联网"),
    ("计算机", "IT互联网"),
    ("互联网", "IT互联网"),
    ("通信", "IT互联网"),
    ("网络", "IT互联网"),
    ("程序", "IT互联网"),
    ("数据", "IT互联网"),
    ("电商", "IT互联网"),
    ("前端", "IT互联网"),
    ("后端", "IT互联网"),
    ("安卓", "IT互联网"),
    ("android", "IT互联网"),
    ("ios", "IT互联网"),
    ("算法", "IT互联网"),
    ("运维", "IT互联网"),
    ("测试工程师", "IT互联网"),
    ("产品经理", "IT互联网"),
    ("人工智能", "IT互联网"),
    ("大数据", "IT互联网"),
    ("云计算", "IT互联网"),
    ("架构师", "IT互联网"),
    ("软件开发", "IT互联网"),
    ("水产", "农林牧渔"),
    ("养殖", "农林牧渔"),
    ("渔", "农林牧渔"),
    ("畜牧", "农林牧渔"),
    ("农业", "农林牧渔"),
    ("林业", "农林牧渔"),
    ("医疗", "医疗健康"),
    ("护理", "医疗健康"),
    ("卫生", "医疗健康"),
    ("药", "医疗健康"),
    ("教师", "教育培训"),
    ("教育", "教育培训"),
    ("培训", "教育培训"),
    ("银行", "金融"),
    ("保险", "金融"),
    ("证券", "金融"),
    ("会计", "金融"),
    ("财务", "金融"),
    ("建筑", "建筑房产"),
    ("施工", "建筑房产"),
    ("物业", "建筑房产"),
    ("机械", "制造业"),
    ("制造", "制造业"),
    ("电子", "制造业"),
    ("汽车", "制造业"),
    ("焊", "制造业"),
    ("普工", "制造业"),
    ("操作工", "制造业"),
    ("车间", "制造业"),
    ("餐饮", "餐饮住宿"),
    ("住宿", "餐饮住宿"),
    ("酒店", "餐饮住宿"),
    ("厨师", "餐饮住宿"),
    ("服务员", "餐饮住宿"),
    ("零售", "零售"),
    ("销售", "零售"),
    ("导购", "零售"),
    ("收银", "零售"),
    ("物流", "交通物流"),
    ("运输", "交通物流"),
    ("快递", "交通物流"),
    ("司机", "交通物流"),
    ("设计", "文化传媒"),
    ("传媒", "文化传媒"),
    ("广告", "文化传媒"),
    ("影视", "文化传媒"),
)

# 人社部职业分类里的兜底大类：对用户没有区分价值，统一归到「其他」。
_GENERIC_CATEGORIES = {
    "其他",
    "其他人员",
    "专业技术人员",
    "不便分类的其他从业人员",
    "生产制造及有关人员",
    "商业、服务业人员",
    "办事人员和有关人员",
    "农、林、牧、渔、水利业生产人员",
}


def normalize_city(value: str | None) -> str:
    """城市统一去掉末尾「市」，与库内「北京/上海」写法保持一致。"""
    city = (value or "").strip()
    return city[:-1] if city.endswith("市") else city


def normalize_education(*texts: str | None) -> str:
    text = " ".join(item for item in texts if item)
    for word, label in _EDUCATION_RULES:
        if word in text:
            return label
    return "不限"


def normalize_experience(*texts: str | None) -> str:
    """把「3年以上」「1-3年」「应届」等写法归一到现有 6 个经验档位。"""
    text = " ".join(item for item in texts if item)
    if not text:
        return "不限"
    if any(word in text for word in _EXP_NONE_WORDS):
        return "不限"
    match = _EXP_RANGE.search(text)
    if not match:
        return "不限"
    start = int(match.group(1))
    if start <= 1:
        return "1-3年"
    if start <= 2:
        return "2-4年"
    if start <= 3:
        return "3-5年"
    return "5年以上"


def normalize_industry(category: str | None, title: str | None = "") -> str:
    text = f"{category or ''} {title or ''}".lower()
    for word, industry in _INDUSTRY_RULES:
        if word in text:
            return industry
    fallback = (category or "").strip()
    if not fallback or fallback in _GENERIC_CATEGORIES:
        return "其他"
    return fallback[:50]
