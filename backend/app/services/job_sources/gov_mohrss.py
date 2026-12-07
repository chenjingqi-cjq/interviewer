"""人社部中国公共招聘网采集器（公开岗位信息）。

只取岗位公开字段：岗位名、单位、地区、薪资、岗位描述、发布机构、来源链接与发布时间；
联系人/联系电话属于个人信息，不采集、不落库。
"""

from __future__ import annotations

import html as html_lib
import json
import re
import time

import requests

from ..resume_parser import match_skills
from .base import NormalizedPosition
from .normalize import (
    looks_like_city,
    normalize_city,
    normalize_education,
    normalize_experience,
    normalize_industry,
    parse_city,
)

SOURCE = "gov_mohrss"
SOURCE_NAME = "人社部公共招聘网"
BASE_URL = "http://job.mohrss.gov.cn/cjobs/jobinfolist/listJobinfolist"
DETAIL_URL = "http://job.mohrss.gov.cn/cjobs/jobinfolist/cb21/showgw?id={}"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
    ),
    "Accept-Language": "zh-CN,zh;q=0.9",
}
# 列表页筛选用的学历代码（人社部标准代码）。
EDUCATION_CODES = {"博士": "11", "硕士": "14", "本科": "21", "大专": "31"}
MAX_PAGES = 100
_PROVINCE_SUFFIXES = ("省", "自治区", "特别行政区")
_MUNICIPALITIES = (
    ("北京市", "北京"),
    ("上海市", "上海"),
    ("天津市", "天津"),
    ("重庆市", "重庆"),
)
_PROVINCE_PREFIXES = (
    "北京市", "天津市", "上海市", "重庆市", "河北省", "山西省", "辽宁省",
    "吉林省", "黑龙江省", "江苏省", "浙江省", "安徽省", "福建省", "江西省",
    "山东省", "河南省", "湖北省", "湖南省", "广东省", "海南省", "四川省",
    "贵州省", "云南省", "陕西省", "甘肃省", "青海省", "台湾省",
    "内蒙古自治区", "广西壮族自治区", "西藏自治区", "宁夏回族自治区",
    "新疆维吾尔自治区", "香港特别行政区", "澳门特别行政区",
)


def _strip_province(value: str) -> str:
    for prefix in _PROVINCE_PREFIXES:
        if value.startswith(prefix) and len(value) > len(prefix):
            return value[len(prefix):]
    return value


# 源数据只给了区县名、且 cpca 内置区划未收录时的兜底映射。
_DISTRICT_CITY_FALLBACK = {
    "潞州区": "长治",
    "广信区": "上饶",
    "屯留区": "长治",
    "神农架林区": "神农架",
}


def _resolve_city(raw: dict, current: str) -> str:
    """城市不是地级市时，按地址/区县用 cpca 补齐；补不出则保留原值。"""
    if looks_like_city(current):
        return current
    area = str(raw.get("area_") or "").strip()
    detail = str(raw.get("acb202") or "").strip()
    district = str(raw.get("aab302") or "").strip()
    fallback = _DISTRICT_CITY_FALLBACK.get(district) or _DISTRICT_CITY_FALLBACK.get(current)
    if fallback:
        return fallback
    for text in (detail, f"{area}{district}", f"{area}{current}", current):
        resolved = parse_city(text)
        if resolved:
            return resolved
    return current


def _city_from(raw: dict) -> str:
    """area_ 有时是省级字段，需从完整地址/区县字段里再提取地级市。"""
    return _resolve_city(raw, _city_from_basic(raw))


def _city_from_basic(raw: dict) -> str:
    """规则提取城市：直辖市、发布机构、地址、区县依次判断。"""
    area = str(raw.get("area_") or "").strip()
    detail = str(raw.get("acb202") or "").strip()
    district = str(raw.get("aab302") or "").strip()

    def last_segment(value: str) -> str:
        # 「大厂街道,南京」「杨舍镇,张家港」这类脏值取最后一段。
        return re.split(r"[,，]", value)[-1].strip()

    # 直辖市优先按地址前缀识别，避免「西城区」这类区县露出。
    for prefix, name in _MUNICIPALITIES:
        if detail.startswith(prefix) or area.startswith(prefix) or district.startswith(prefix):
            return name

    # 区县字段无法直接看出地级市时，从发布机构名开头提取（如「南京市劳动就业管理中心」）。
    organization = str(raw.get("org_") or "").strip()
    for prefix in _PROVINCE_PREFIXES:
        if organization.startswith(prefix):
            organization = organization[len(prefix):]
            break
    org_city = re.match(r"([\u4e00-\u9fa5]{2,8}?市)", organization)
    if org_city:
        candidate = normalize_city(org_city.group(1))
        if candidate and not any(
            word in candidate
            for word in ("人力资源", "市场", "人才", "就业", "服务", "中心", "劳动", "社会保障", "职业介绍")
        ):
            return candidate

    if area:
        area_value = last_segment(area)
        if area_value and not area_value.endswith(_PROVINCE_SUFFIXES):
            return normalize_city(_strip_province(area_value))
    rest = detail
    if area and rest.startswith(area):
        rest = rest[len(area):]
    matched = re.match(r"(.{2,12}?(?:市|自治州|地区|盟))", last_segment(rest))
    if matched:
        return normalize_city(_strip_province(matched.group(1)))
    district_value = last_segment(district)
    if district_value and district_value != area:
        matched = re.match(r"(.{2,12}?(?:市|自治州|地区|盟))", district_value)
        if matched:
            return normalize_city(_strip_province(matched.group(1)))
        if not district_value.endswith(_PROVINCE_SUFFIXES):
            return normalize_city(_strip_province(district_value))
    return normalize_city(last_segment(area) or district_value)


def _fetch_page(
    page: int,
    keyword: str = "",
    education: str = "",
    area: str = "",
    order: str = "score",
    timeout: int = 20,
) -> list[dict]:
    params: dict[str, object] = {"pageNo": page, "orderType": order}
    if keyword:
        params["textfield"] = keyword
    if education and education in EDUCATION_CODES:
        params["aac011"] = EDUCATION_CODES[education]
    if area:
        params["AREA"] = area
    response = requests.get(BASE_URL, params=params, headers=HEADERS, timeout=timeout)
    response.raise_for_status()
    text = response.content.decode("utf-8", "ignore")
    matched = re.search(r'id="findjoblist"[^>]*value="([^"]*)"', text)
    if not matched:
        return []
    try:
        data = json.loads(html_lib.unescape(matched.group(1)))
    except json.JSONDecodeError:
        return []
    return data if isinstance(data, list) else []


def _to_position(raw: dict) -> NormalizedPosition | None:
    title = str(raw.get("aca112") or "").strip()
    company = str(raw.get("aab004") or "").strip()
    if not title or not company:
        return None
    city = _city_from(raw)
    district = str(raw.get("aab302") or "").strip()
    category = str(raw.get("aca111_") or "").strip()
    description = str(raw.get("acb22a") or "").strip()
    salary_value = raw.get("acb241")
    salary = ""
    if isinstance(salary_value, (int, float)) and salary_value > 0:
        salary = f"{int(salary_value)}元以上"

    parts: list[str] = []
    if description:
        parts.append(description)
    location = f"{city}{district}" if city or district else ""
    if location:
        parts.append(f"工作地点：{location}")
    if salary:
        parts.append(f"薪资范围：{salary}")
    org = str(raw.get("org_") or "").strip()
    if org:
        parts.append(f"发布机构：{org}")
    jd_text = "\n".join(parts) or "该岗位暂未提供详细说明。"

    job_id = raw.get("acb200")
    return NormalizedPosition(
        title=title,
        company=company,
        industry=normalize_industry(category, title),
        city=city,
        education=normalize_education(description, title),
        experience=normalize_experience(description),
        jd_text=jd_text,
        skills=match_skills(f"{title} {description}"),
        salary=salary,
        source=SOURCE,
        source_ref=str(job_id or ""),
        source_url=DETAIL_URL.format(job_id) if job_id else "",
        published_at=str(raw.get("s_uptime") or raw.get("s_aae397") or "").strip(),
        domain="it",
        raw={
            key: raw.get(key)
            for key in (
                "acb200",
                "aca112",
                "aab004",
                "area_",
                "acb202",
                "aab302",
                "aca111_",
                "acb241",
                "acb22a",
                "org_",
                "s_uptime",
                "s_aae397",
            )
        },
    )


def fetch_positions(
    pages: int = 1,
    keyword: str = "",
    education: str = "",
    area: str = "",
    delay: float = 0.5,
    log=None,
) -> list[NormalizedPosition]:
    """按页拉取岗位；单页失败即停止，避免对公开站点持续重试。"""
    page_count = max(1, min(int(pages or 1), MAX_PAGES))
    results: list[NormalizedPosition] = []
    seen: set[tuple[str, str, str]] = set()
    for page in range(1, page_count + 1):
        try:
            rows = _fetch_page(page, keyword=keyword, education=education, area=area)
        except requests.RequestException as exc:
            if log:
                log(f"第 {page} 页请求失败：{exc}")
            break
        if not rows:
            break
        for raw in rows:
            item = _to_position(raw)
            if item is None:
                continue
            key = (item.title, item.company, item.city)
            if key in seen:
                continue
            seen.add(key)
            results.append(item)
        if delay:
            time.sleep(delay)
    return results
