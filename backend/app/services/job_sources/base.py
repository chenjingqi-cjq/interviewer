"""接入层公共模型：所有数据源最终都归一成 NormalizedPosition。"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field


@dataclass
class NormalizedPosition:
    """跨数据源统一的岗位结构，字段与 positions 表一一对应。"""

    title: str
    company: str = ""
    industry: str = ""
    city: str = ""
    education: str = ""
    experience: str = ""
    jd_text: str = ""
    skills: list[str] = field(default_factory=list)
    salary: str = ""
    source: str = ""
    source_ref: str = ""
    source_url: str = ""
    published_at: str = ""
    domain: str = "it"
    raw: dict = field(default_factory=dict)


def make_dedup_key(title: str, company: str, city: str) -> str:
    """跨源去重键：标题+公司+城市，忽略空白；同一岗位重复同步只更新不新增。"""
    text = "|".join(
        re.sub(r"\s+", "", part or "") for part in (title, company, city)
    )
    return hashlib.sha1(text.encode("utf-8")).hexdigest() if text.strip("|") else ""
