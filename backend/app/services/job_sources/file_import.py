"""岗位文件导入：CSV / JSON / XLSX，支持常见中英文字段名映射。

用于「公开数据集」与「企业自有数据」两类来源；导入后与其它来源走同一套
归一、去重与入库逻辑。
"""

from __future__ import annotations

import csv
import io
import json
import re

from ..resume_parser import match_skills
from ..archive_guard import ArchiveTooLarge, validate_office_archive
from .base import NormalizedPosition
from .normalize import (
    CANONICAL_INDUSTRIES,
    normalize_education,
    normalize_experience,
    normalize_industry,
    resolve_city,
)

FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "title": ("title", "job_title", "岗位名称", "职位名称", "岗位", "职位", "name"),
    "company": ("company", "公司", "公司名称", "单位", "单位名称", "企业", "企业名称", "employer"),
    "industry": ("industry", "行业", "所属行业", "职业分类", "category"),
    "city": ("city", "城市", "地区", "工作地点", "所在地", "location"),
    "education": ("education", "学历", "学历要求", "最低学历", "degree"),
    "experience": ("experience", "经验", "经验要求", "工作年限", "years"),
    "jd_text": ("jd_text", "jd", "description", "岗位描述", "职位描述", "岗位职责", "任职要求", "详情"),
    "salary": ("salary", "薪资", "月薪", "薪资范围", "薪酬", "pay"),
    "skills": ("skills", "skill_tags", "技能", "技能标签", "关键词"),
    "source_ref": ("source_ref", "id", "job_id", "岗位编号", "职位编号", "外部ID"),
    "source_url": ("source_url", "url", "链接", "详情链接", "origin_url"),
    "published_at": ("published_at", "发布时间", "发布日期", "date", "publish_date"),
    "domain": ("domain", "领域"),
}


def decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "ignore")


def _pick(row: dict, field: str) -> str:
    normalized = {
        str(key).strip().lower(): value
        for key, value in row.items()
        if key is not None
    }
    for alias in FIELD_ALIASES[field]:
        if alias.lower() in normalized:
            value = normalized[alias.lower()]
            return "" if value is None else str(value).strip()
    return ""


def _safe_http_url(value: str) -> str:
    """岗位原始链接只允许 http/https，阻断 javascript: 等存储型 XSS。"""
    text = (value or "").strip()
    return text if re.match(r"^https?://", text, re.IGNORECASE) else ""


def _split_skills(value: str) -> list[str]:
    if not value:
        return []
    for separator in ("、", "，", "；", ";", "|"):
        value = value.replace(separator, ",")
    return [item.strip() for item in value.split(",") if item.strip()]


def positions_from_rows(rows: list[dict], source: str) -> list[NormalizedPosition]:
    """把任意结构的行数据映射成统一岗位；缺标题的行直接跳过。"""
    items: list[NormalizedPosition] = []
    seen: set[tuple[str, str, str]] = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        title = _pick(row, "title")
        if not title:
            continue
        company = _pick(row, "company")
        city = resolve_city(_pick(row, "city"))
        raw_industry = _pick(row, "industry")
        industry = raw_industry if raw_industry in CANONICAL_INDUSTRIES else normalize_industry(raw_industry, title)
        jd_text = _pick(row, "jd_text") or f"{title}（导入岗位，未提供详细 JD）"
        raw_education = _pick(row, "education")
        raw_experience = _pick(row, "experience")
        skills = _split_skills(_pick(row, "skills"))
        key = (title, company, city)
        if key in seen:
            continue
        seen.add(key)
        source_url = _safe_http_url(_pick(row, "source_url"))
        source_ref = _pick(row, "source_ref") or source_url or f"{title}|{company}"
        items.append(
            NormalizedPosition(
                title=title,
                company=company,
                industry=industry,
                city=city,
                education=(
                    normalize_education(raw_education, jd_text)
                    if raw_education
                    else normalize_education(jd_text)
                ),
                experience=(
                    normalize_experience(raw_experience)
                    if raw_experience
                    else normalize_experience(jd_text)
                ),
                jd_text=jd_text,
                skills=skills or match_skills(f"{title} {jd_text}"),
                salary=_pick(row, "salary"),
                source=source,
                source_ref=source_ref,
                source_url=source_url,
                published_at=_pick(row, "published_at"),
                domain=_pick(row, "domain") or "it",
                raw={"imported": True},
            )
        )
    return items


def parse_file(data: bytes, filename: str) -> list[dict]:
    """按扩展名解析文件为行字典列表。"""
    name = (filename or "").lower()
    if name.endswith(".json"):
        payload = json.loads(decode_text(data))
        if isinstance(payload, dict):
            for key in ("items", "data", "results", "jobs", "rows"):
                if isinstance(payload.get(key), list):
                    payload = payload[key]
                    break
        if not isinstance(payload, list):
            raise ValueError("JSON 文件需为岗位数组，或包含 items/data/results 数组")
        return [row for row in payload if isinstance(row, dict)]
    if name.endswith((".csv", ".tsv")):
        text = decode_text(data)
        try:
            dialect = csv.Sniffer().sniff(text[:2048], delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        reader = csv.DictReader(io.StringIO(text), dialect=dialect)
        return [dict(row) for row in reader]
    if name.endswith(".xlsx"):
        try:
            validate_office_archive(data, max_total=120 * 1024 * 1024, max_entries=20000)
        except ArchiveTooLarge as exc:
            raise ValueError(str(exc)) from exc
        try:
            from openpyxl import load_workbook
        except ImportError as exc:  # pragma: no cover - 依赖缺失时给出可操作提示
            raise ValueError(
                "服务器未安装 openpyxl，无法解析 Excel；请另存为 CSV 后导入"
            ) from exc
        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        sheet = workbook.active
        rows = sheet.iter_rows(values_only=True)
        headers = [str(cell or "").strip() for cell in next(rows, [])]
        result = []
        for values in rows:
            row = {
                headers[index]: values[index]
                for index in range(min(len(headers), len(values)))
                if headers[index]
            }
            result.append(row)
        workbook.close()
        return result
    raise ValueError("仅支持 .csv / .tsv / .json / .xlsx 文件")
