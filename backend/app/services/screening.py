"""JD 解析、五维加权打分与筛选结论生成（LLM 失败自动回退规则引擎）。"""

from __future__ import annotations

import math
import re
from datetime import date

from ..services import llm
from ..services.job_domain import domain_label
from ..services.resume_parser import match_skills

_JD_YEARS_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(?:[+＋]\s*)?年(?:以上)?(?:工作|开发|相关|从业)?经验"
    r"|(\d+(?:\.\d+)?)\s*(?:-|~|至)\s*\d+(?:\.\d+)?\s*年"
    r"|(\d+(?:\.\d+)?)\s*年(?:以上)"
)
_RESUME_YEARS_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*年(?:以上)?(?:的)?(?:工作|开发|相关|从业)?经验"
)
_RANGE_RE = re.compile(
    r"((?:19|20)\d{2})\s*(?:[.\-/年]\s*(\d{1,2}))?\s*"
    r"(?:-|~|—|–|至|到|to)\s*"
    r"((?:19|20)\d{2}|至今|现在|今)(?:\s*[.\-/年]\s*(\d{1,2}))?",
    re.I,
)
_QUANT_RE = re.compile(r"\d+(?:\.\d+)?\s*(?:%|％|万|倍|人|QPS|qps)")
_EDU_LEVELS = (
    (re.compile(r"博士|phd|doctor", re.I), 4, "博士"),
    (re.compile(r"硕士|研究生|master", re.I), 3, "硕士"),
    (re.compile(r"本科|学士|bachelor", re.I), 2, "本科"),
    (re.compile(r"大专|专科|associate", re.I), 1, "大专"),
    (re.compile(r"高中|中专", re.I), 0, "高中/中专"),
)

DIMENSIONS = [
    ("skill", "技能匹配", 40),
    ("experience", "经验匹配", 25),
    ("projects", "项目与成果", 20),
    ("education", "教育与证书", 10),
    ("stability", "稳定性与表达", 5),
]


def _round_half_up(value: float) -> int:
    return int(math.floor(value + 0.5))


def _first_number(*groups) -> float | None:
    for value in groups:
        if value:
            try:
                return float(value)
            except ValueError:
                continue
    return None


def extract_jd_years(jd_text: str) -> float | None:
    matched = _JD_YEARS_RE.search(jd_text or "")
    if not matched:
        return None
    return _first_number(*matched.groups())


def _ranges(text: str) -> list[tuple[float, float]]:
    today = date.today()
    now = today.year + (today.month - 1) / 12
    results: list[tuple[float, float]] = []
    for matched in _RANGE_RE.finditer(text or ""):
        start_year = int(matched.group(1))
        start_month = int(matched.group(2)) if matched.group(2) else 1
        start = start_year + (max(1, min(12, start_month)) - 1) / 12
        end_token = matched.group(3)
        if end_token in ("至今", "现在", "今"):
            end = now
        else:
            end_year = int(end_token)
            end_month = int(matched.group(4)) if matched.group(4) else 12
            end = end_year + (max(1, min(12, end_month)) - 1) / 12
        if end < start:
            continue
        if (start, end) not in results:
            results.append((start, end))
    results.sort()
    return results


def extract_resume_years(text: str) -> float | None:
    matched = _RESUME_YEARS_RE.search(text or "")
    if matched:
        try:
            return min(float(matched.group(1)), 50.0)
        except ValueError:
            pass
    ranges = _ranges(text)
    if ranges:
        return round(ranges[-1][1] - ranges[0][0], 1)
    return None


def _education_level(text: str) -> tuple[int, str] | None:
    for pattern, level, name in _EDU_LEVELS:
        if pattern.search(text or ""):
            return level, name
    return None


def _stability(work_text: str, work_paragraphs: list[str]) -> dict:
    ranges = _ranges(work_text)
    gaps = []
    for previous, current in zip(ranges, ranges[1:]):
        gap = current[0] - previous[1]
        if gap > 0:
            gaps.append(gap)
    has_long_gap = any(gap >= 0.5 for gap in gaps)
    complete = bool(work_paragraphs) and bool(ranges) and all(
        len(paragraph.strip()) >= 15 for paragraph in work_paragraphs
    )
    last_duration = round(ranges[-1][1] - ranges[-1][0], 1) if ranges else None
    changes = max(0, len(ranges) - 1) if len(ranges) >= 2 else 0

    if not work_paragraphs:
        score, note = 0, "简历中没有工作经历段落"
    elif complete and not has_long_gap:
        score, note = 5, "工作经历连续且段落信息完整，无 6 个月以上空窗"
    elif complete or (not has_long_gap and ranges):
        score, note = 3, "工作经历基本完整，但存在空窗或段落信息不足"
    else:
        score, note = 1, "工作经历段落信息不足或存在明显空窗"

    return {
        "score": score,
        "note": note,
        "last_duration": last_duration,
        "changes": changes,
    }


def _screening_rule(resume: dict, jd_text: str) -> dict:
    parsed = resume.get("parsed") or {}
    resume_text = resume.get("content_text") or ""
    jd_skills = match_skills(jd_text)
    resume_skills = set(parsed.get("skills") or [])
    matched = [skill for skill in jd_skills if skill in resume_skills]
    missing = [skill for skill in jd_skills if skill not in resume_skills]

    # 技能匹配 40
    if jd_skills:
        skill_score = 40 * len(matched) / len(jd_skills)
        skill_note = f"命中 {len(matched)}/{len(jd_skills)} 项 JD 技能"
    else:
        skill_score = 0
        skill_note = "JD 中未识别到明确技能关键词"

    # 经验匹配 25
    jd_years = extract_jd_years(jd_text)
    work_text = "\n".join(parsed.get("work") or [])
    resume_years = extract_resume_years(work_text) if work_text else None
    if resume_years is None:
        resume_years = extract_resume_years(resume_text)
    if jd_years is None:
        experience_score = 25
        experience_note = "岗位未明确年限要求，默认满分"
    elif resume_years is None:
        experience_score = 0
        experience_note = f"岗位要求约 {jd_years:g} 年经验，简历未体现明确年限"
    elif jd_years - resume_years >= 3:
        experience_score = 0
        experience_note = f"岗位要求约 {jd_years:g} 年，简历约 {resume_years:g} 年，差距 3 年以上"
    else:
        experience_score = 25 * min(resume_years / jd_years, 1.0)
        experience_note = f"岗位要求约 {jd_years:g} 年，简历约 {resume_years:g} 年"

    # 项目与成果 20
    project_paragraphs = [p for p in (parsed.get("projects") or []) if p.strip()]
    has_quant = any(_QUANT_RE.search(p) for p in project_paragraphs)
    if len(project_paragraphs) >= 2 and has_quant:
        project_score = 20
        project_note = f"项目段落 {len(project_paragraphs)} 段，且含量化结果"
    elif len(project_paragraphs) >= 2 or has_quant:
        project_score = 12
        missing_parts = "项目段落不少于 2 段" if len(project_paragraphs) < 2 else "量化结果"
        project_note = f"仅满足其一（项目段落 {len(project_paragraphs)} 段，{'有' if has_quant else '无'}量化结果），缺{missing_parts}"
    else:
        project_score = 0
        project_note = "未发现项目经历或量化成果"

    # 教育与证书 10
    jd_education = _education_level(jd_text)
    resume_education = _education_level(resume_text)
    if jd_education is None:
        education_score = 8
        education_note = "JD 未明确学历要求，给基础分 8"
    elif resume_education is not None and resume_education[0] >= jd_education[0]:
        education_score = 10
        education_note = f"简历学历（{resume_education[1]}）满足岗位要求（{jd_education[1]}）"
    else:
        education_score = 0
        actual = resume_education[1] if resume_education else "未识别"
        education_note = f"简历学历（{actual}）低于岗位要求（{jd_education[1]}）"

    # 稳定性与表达 5
    stability = _stability(work_text, parsed.get("work") or [])
    stability_score = stability["score"]
    stability_note = stability["note"]

    details = [
        {"name": name, "score": round(value, 1), "max": maximum, "note": note}
        for (key, name, maximum), (value, note) in zip(
            DIMENSIONS,
            [
                (skill_score, skill_note),
                (experience_score, experience_note),
                (project_score, project_note),
                (education_score, education_note),
                (stability_score, stability_note),
            ],
        )
    ]
    total = _round_half_up(sum(item["score"] for item in details))
    verdict = "pass" if total >= 75 else ("hold" if total >= 60 else "reject")

    risks: list[str] = []
    if jd_years is not None and resume_years is not None and jd_years - resume_years >= 2:
        risks.append(
            f"岗位要求约 {jd_years:g} 年经验，简历约 {resume_years:g} 年，年限差距较大。"
        )
    if len(missing) >= 2:
        risks.append(f"缺少 {len(missing)} 项岗位必备技能：{'、'.join(missing[:5])}。")
    if not project_paragraphs:
        risks.append("简历中未发现项目经历，难以判断实际交付能力。")
    if stability["last_duration"] is not None and stability["last_duration"] < 0.5:
        risks.append("最近一段工作经历不足 6 个月，存在稳定性风险。")
    if stability["changes"] >= 3:
        risks.append(f"工作经历显示跳槽次数较多（{stability['changes']} 次），需关注稳定性。")

    if jd_years is None:
        years_text = "岗位未明确年限要求"
    elif resume_years is None:
        years_text = f"岗位要求约 {jd_years:g} 年经验，简历未体现明确年限"
    else:
        years_text = f"岗位要求约 {jd_years:g} 年经验，简历约 {resume_years:g} 年"
    labels = {"pass": "通过", "hold": "待定", "reject": "不通过"}
    summary = (
        f"具备 {len(matched)}/{len(jd_skills)} 项岗位核心技能，{years_text}，"
        f"建议{labels[verdict]}。"
    )

    return {
        "score": total,
        "matched_skills": matched,
        "missing_skills": missing,
        "risks": risks,
        "summary": summary,
        "verdict": verdict,
        "details": details,
    }


def _as_number(value) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return None


def _validate_llm_result(data: dict) -> dict:
    if not isinstance(data, dict):
        raise llm.LLMFallback("invalid_shape")
    score = _as_number(data.get("score"))
    if score is None or not 0 <= score <= 100:
        raise llm.LLMFallback("invalid_score")
    verdict = str(data.get("verdict") or "").lower()
    if verdict not in ("pass", "hold", "reject"):
        raise llm.LLMFallback("invalid_verdict")
    summary = data.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        raise llm.LLMFallback("invalid_summary")
    for field in ("matched_skills", "missing_skills", "risks"):
        value = data.get(field)
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise llm.LLMFallback(f"invalid_{field}")
    details = data.get("details")
    if not isinstance(details, list) or len(details) != 5:
        raise llm.LLMFallback("invalid_details")
    normalized_details = []
    for item in details:
        if not isinstance(item, dict):
            raise llm.LLMFallback("invalid_details")
        item_score = _as_number(item.get("score"))
        item_max = _as_number(item.get("max"))
        if item_score is None or item_max is None or not isinstance(item.get("name"), str):
            raise llm.LLMFallback("invalid_details")
        normalized_details.append(
            {
                "name": item["name"],
                "score": round(item_score, 1),
                "max": int(item_max),
                "note": str(item.get("note") or ""),
            }
        )
    return {
        "score": _round_half_up(score),
        "matched_skills": list(data["matched_skills"]),
        "missing_skills": list(data["missing_skills"]),
        "risks": list(data["risks"]),
        "summary": summary.strip(),
        "verdict": verdict,
        "details": normalized_details,
    }


_SCREENING_SYSTEM = (
    "你是资深招聘专家，负责把简历与岗位 JD 做量化匹配。"
    "必须客观、按 5 个维度打分，禁止编造简历中不存在的信息。"
)

_SCREENING_SCHEMA = (
    '{"score": 0-100 的整数, "matched_skills": ["标准技能名"], '
    '"missing_skills": ["JD 要求但简历缺失的技能"], "risks": ["中文风险点"], '
    '"summary": "一句话结论", "verdict": "pass|hold|reject", '
    '"details": [{"name": "技能匹配|经验匹配|项目与成果|教育与证书|稳定性与表达", '
    '"score": 数字, "max": 40|25|20|10|5, "note": "计算说明"}]}'
)


def screen_resume(
    resume: dict, jd_text: str, job_title: str = "", domain: str = "it"
) -> dict:
    rule_result = _screening_rule(resume, jd_text)
    parsed = resume.get("parsed") or {}
    user_prompt = (
        f"岗位名称：{job_title or '未填写'}\n"
        f"岗位方向：{domain_label(domain)}\n"
        f"岗位 JD：\n{(jd_text or '')[:4000]}\n\n"
        f"简历结构化信息：{parsed}\n"
        f"简历原文（截断）：\n{(resume.get('content_text') or '')[:8000]}"
    )
    try:
        data = llm.complete_json(
            _SCREENING_SYSTEM, user_prompt, _SCREENING_SCHEMA, stage="screening"
        )
        result = _validate_llm_result(data)
        result["engine"] = llm.engine_name()
        return result
    except llm.LLMFallback as exc:
        llm.log_fallback("screening", exc.reason)
        rule_result["engine"] = "fallback"
        return rule_result
