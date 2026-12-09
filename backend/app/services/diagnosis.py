"""简历诊断：六维规则评分（总分、职位匹配、结构完整度、排版规范、真诚度、亮点）。"""

from __future__ import annotations

import re

from ..services.resume_parser import match_skills

DIMENSION_LABELS = {
    "overall": "总分",
    "job_match": "职位匹配",
    "structure": "结构完整度",
    "formatting": "排版规范",
    "sincerity": "真诚度",
    "highlights": "亮点呈现",
}
_EN_DIMENSION_LABELS = {
    "overall": "Overall",
    "job_match": "Role fit",
    "structure": "Structure",
    "formatting": "Formatting",
    "sincerity": "Sincerity",
    "highlights": "Highlights",
}

_SECTION_LABELS = {
    "education": "教育背景",
    "work": "工作经历",
    "projects": "项目经历",
    "skills": "技能",
}
_EN_SECTION_LABELS = {
    "education": "education",
    "work": "work experience",
    "projects": "project experience",
    "skills": "skills",
}
_SECTION_WEIGHT = {"education": 25, "work": 25, "projects": 25, "skills": 25}

_QUANT_RE = re.compile(
    r"\d+(?:\.\d+)?\s*(?:%|％|万|亿|倍|人|次|项|个|年|天|小时|ms|毫秒|QPS|qps)"
)
_ACTION_WORDS = ("负责", "主导", "牵头", "参与", "推动", "搭建", "设计", "实现", "优化", "完成")
_EMPTY_WORDS = ("努力", "认真", "踏实", "积极", "热情", "吃苦耐劳", "团队精神", "执行力强")
_AWARD_KEYWORDS = ("证书", "资格证", "获奖", "奖学金", "专利", "论文", "竞赛", "荣誉", "执业兽医")
_SPECIAL_RE = re.compile(r"[★☆◆◇■□○●▲△→←↑↓✔✖☑☒]|\ud83c[\udc00-\udfff]|\ud83d[\udc00-\udfff]")

_SUGGESTIONS = {
    "job_match": "补充与目标岗位 JD 直接相关的技能与项目经历，提升岗位匹配度。",
    "structure": "补齐教育背景、工作经历、项目经历与技能四个分段，便于快速定位信息。",
    "formatting": "控制篇幅在 500–5000 字，拆分超长段落并减少特殊符号。",
    "sincerity": "用具体动作与量化结果替代「努力」「认真」等空泛表述。",
    "highlights": "增加可量化成果、证书奖项与核心技术栈，强化简历亮点。",
}
_EN_SUGGESTIONS = {
    "job_match": "Add skills and project experience that directly match the target JD to improve role fit.",
    "structure": "Use four clear sections — education, work experience, projects and skills — so information is easy to find.",
    "formatting": "Keep the resume within 500–5000 characters, split overly long paragraphs and reduce special symbols.",
    "sincerity": "Replace vague wording such as “hard-working” or “responsible” with concrete actions and quantified results.",
    "highlights": "Add quantified outcomes, certifications/awards and your core tech stack to strengthen the highlights.",
}

# 英文模式下用于描述格式问题的短句，与中文 notes 一一对应。
_EN_FORMAT_NOTES = {
    "too_short": "too short",
    "too_long": "too long",
    "few_sections": "too few sections",
    "long_line": "an overly long line",
    "special": "many special symbols",
    "few_lines": "too few lines",
}


def _is_en(language: str) -> bool:
    return str(language or "").lower() in {"en", "bilingual"}


def _clamp(value: float) -> int:
    return max(0, min(100, int(round(value))))


def _section_present(parsed: dict, key: str) -> bool:
    value = parsed.get(key)
    if isinstance(value, str):
        return bool(value.strip())
    return any(str(item).strip() for item in (value or []))


def _job_match(parsed: dict, jd_text: str, english: bool = False) -> tuple[int, str]:
    jd_text = (jd_text or "").strip()
    if not jd_text:
        return 70, (
            "No JD provided, so role fit uses a baseline of 70."
            if english
            else "未提供 JD，职位匹配按基准 70 分计算。"
        )
    jd_skills = match_skills(jd_text)
    resume_skills = {str(skill) for skill in (parsed.get("skills") or [])}
    if not jd_skills:
        return 70, (
            "No clear skill keywords found in the JD, so role fit uses a baseline of 70."
            if english
            else "JD 未识别到明确技能关键词，职位匹配按基准 70 分计算。"
        )
    matched = [skill for skill in jd_skills if skill in resume_skills]
    score = _clamp(100 * len(matched) / len(jd_skills))
    if not matched:
        comment = (
            f"No JD skills matched; consider adding {len(jd_skills)} core role skills."
            if english
            else f"未命中 JD 技能，建议补充 {len(jd_skills)} 项岗位核心技能。"
        )
    else:
        comment = (
            f"Matched {len(matched)}/{len(jd_skills)} core JD skills."
            if english
            else f"命中 {len(matched)}/{len(jd_skills)} 项 JD 核心技能。"
        )
        missing = [skill for skill in jd_skills if skill not in resume_skills]
        if missing:
            comment += (
                f" Still missing: {', '.join(missing[:4])}."
                if english
                else f" 仍缺：{'、'.join(missing[:4])}。"
            )
    return score, comment


def _structure(parsed: dict, english: bool = False) -> tuple[int, str]:
    present = [
        key for key in _SECTION_LABELS if _section_present(parsed, key)
    ]
    score = sum(_SECTION_WEIGHT[key] for key in present)
    if len(present) == len(_SECTION_LABELS):
        return 100, (
            "Education, work, projects and skills sections are all present."
            if english
            else "教育、工作、项目与技能分段齐全。"
        )
    missing = [
        key for key in _SECTION_LABELS if key not in present
    ]
    if english:
        names = ", ".join(_EN_SECTION_LABELS[key] for key in missing)
        return score, f"Missing {names}; the resume structure is incomplete."
    return score, f"缺少{'、'.join(_SECTION_LABELS[key] for key in missing)}分段，结构完整度偏低。"


def _formatting(content_text: str, parsed: dict, english: bool = False) -> tuple[int, str]:
    text = (content_text or "").strip()
    length = len(re.sub(r"\s", "", text))
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    longest = max((len(line) for line in lines), default=0)
    sections = sum(1 for key in _SECTION_LABELS if _section_present(parsed, key))
    special = len(_SPECIAL_RE.findall(text))

    score = 100
    notes: list[str] = []
    if length < 500:
        score -= 25
        notes.append("too_short")
    elif length > 5000:
        score -= 15
        notes.append("too_long")
    if sections < 3:
        score -= 20
        notes.append("few_sections")
    if longest > 200:
        score -= 15
        notes.append("long_line")
    if special > 10:
        score -= 10
        notes.append("special")
    if len(lines) < 10:
        score -= 10
        notes.append("few_lines")

    score = _clamp(score)
    if english:
        if not notes:
            return score, f"About {length} characters; sections and line width look fine, with few special symbols."
        return score, f"About {length} characters; {', '.join(_EN_FORMAT_NOTES[key] for key in notes)}. Consider trimming or splitting the content."
    if not notes:
        return score, f"篇幅约 {length} 字，分段与行宽规范，无过多特殊符号。"
    cn_notes = {
        "too_short": "正文偏短",
        "too_long": "正文过长",
        "few_sections": "有效分段不足",
        "long_line": "存在超长单行",
        "special": "特殊符号较多",
        "few_lines": "行数偏少",
    }
    return score, f"篇幅约 {length} 字；{'、'.join(cn_notes[key] for key in notes)}，建议精简或拆分内容。"


def _sincerity(content_text: str, english: bool = False) -> tuple[int, str]:
    text = content_text or ""
    quants = len(_QUANT_RE.findall(text))
    actions = sum(1 for word in _ACTION_WORDS if word in text)
    empties = sum(1 for word in _EMPTY_WORDS if word in text)

    score = 55
    score += min(quants, 5) * 4
    score += 15 if actions >= 2 else (8 if actions == 1 else 0)
    score -= min(empties, 4) * 5

    if english:
        detail = f"{quants} quantified statements, {actions} concrete action verbs"
        if empties:
            detail += f", {empties} vague statements"
        return _clamp(score), detail + "."
    detail = f"量化表述 {quants} 处，具体动作词 {actions} 个"
    if empties:
        detail += f"，空泛表述 {empties} 处"
    return _clamp(score), detail + "。"


def _highlights(parsed: dict, content_text: str, english: bool = False) -> tuple[int, str]:
    skills = [str(skill) for skill in (parsed.get("skills") or []) if str(skill).strip()]
    projects = [
        item for item in (parsed.get("projects") or []) if str(item).strip()
    ]
    text = content_text or ""
    awards = [word for word in _AWARD_KEYWORDS if word in text]
    quant = bool(_QUANT_RE.search("\n".join(str(item) for item in projects)))

    score = 45
    score += min(len(skills) * 3, 20)
    score += min(len(projects) * 5, 15)
    score += 15 if awards else 0
    score += 5 if quant else 0

    parts = []
    if skills:
        parts.append(f"{len(skills)} skills" if english else f"技能 {len(skills)} 项")
    if projects:
        parts.append(f"{len(projects)} project entries" if english else f"项目 {len(projects)} 段")
    if awards:
        parts.append(
            f"certificate/award keywords: {', '.join(awards[:3])}"
            if english
            else f"证书/奖项关键词：{'、'.join(awards[:3])}"
        )
    if quant:
        parts.append("projects include quantified results" if english else "项目含量化成果")
    if not parts:
        comment = (
            "No clear highlights found; add skills and achievements."
            if english
            else "未识别到明显亮点，建议补充技能与成果。"
        )
        return _clamp(score), comment
    return _clamp(score), (", ".join(parts) + "." if english else "，".join(parts) + "。")


def diagnose_resume(
    parsed: dict, content_text: str, jd_text: str = "", language: str = "zh"
) -> dict:
    """按规则生成六维诊断结果，供接口落库与返回；language=en 时输出英文文案。"""
    parsed = parsed or {}
    content_text = content_text or ""
    jd_text = jd_text or ""
    english = _is_en(language)
    labels = _EN_DIMENSION_LABELS if english else DIMENSION_LABELS

    job_score, job_comment = _job_match(parsed, jd_text, english)
    structure_score, structure_comment = _structure(parsed, english)
    formatting_score, formatting_comment = _formatting(content_text, parsed, english)
    sincerity_score, sincerity_comment = _sincerity(content_text, english)
    highlight_score, highlight_comment = _highlights(parsed, content_text, english)

    overall = _clamp(
        job_score * 0.25
        + structure_score * 0.20
        + formatting_score * 0.15
        + sincerity_score * 0.15
        + highlight_score * 0.25
    )

    dims = {
        "job_match": (job_score, job_comment),
        "structure": (structure_score, structure_comment),
        "formatting": (formatting_score, formatting_comment),
        "sincerity": (sincerity_score, sincerity_comment),
        "highlights": (highlight_score, highlight_comment),
    }
    dimensions = {
        "overall": {
            "score": overall,
            "comment": (
                f"Weighted score across the six dimensions: {overall}."
                if english
                else f"综合六维加权得分 {overall} 分。"
            ),
        },
        **{
            key: {"score": score, "comment": comment}
            for key, (score, comment) in dims.items()
        },
    }

    if english:
        strengths = [
            f"{labels[key]} is relatively strong ({score} pts)"
            for key, (score, _comment) in dims.items()
            if score >= 75
        ][:3]
        if not strengths:
            best_key = max(dims, key=lambda key: dims[key][0])
            strengths = [
                f"Relative strength: {labels[best_key]} ({dims[best_key][0]} pts)"
            ]
        suggestions = _EN_SUGGESTIONS
    else:
        strengths = [
            f"{DIMENSION_LABELS[key]}表现较好（{score} 分）"
            for key, (score, _comment) in dims.items()
            if score >= 75
        ][:3]
        if not strengths:
            best_key = max(dims, key=lambda key: dims[key][0])
            best_score = dims[best_key][0]
            strengths = [f"相对优势在{DIMENSION_LABELS[best_key]}（{best_score} 分）"]
        suggestions = _SUGGESTIONS

    weaknesses = [
        suggestions[key]
        for key, (score, _comment) in sorted(dims.items(), key=lambda item: item[1][0])
        if score < 70
    ][:3]
    if not weaknesses:
        weakest_key = min(dims, key=lambda key: dims[key][0])
        weaknesses = [suggestions[weakest_key]]

    highlights: list[str] = []
    skills = [str(skill) for skill in (parsed.get("skills") or []) if str(skill).strip()]
    if skills:
        highlights.append(
            f"{len(skills)} skills: {', '.join(skills[:6])}"
            if english
            else f"掌握 {len(skills)} 项技能：{'、'.join(skills[:6])}"
        )
    projects = [item for item in (parsed.get("projects") or []) if str(item).strip()]
    if projects:
        highlights.append(
            f"{len(projects)} project entries"
            if english
            else f"包含 {len(projects)} 段项目经历"
        )
    if _QUANT_RE.search(content_text):
        highlights.append(
            "The resume includes quantified results, which increases credibility"
            if english
            else "简历中含量化成果，可信度更高"
        )
    awards = [word for word in _AWARD_KEYWORDS if word in content_text]
    if awards:
        highlights.append(
            f"Certificate/award keywords: {', '.join(awards[:3])}"
            if english
            else f"具备证书/奖项关键词：{'、'.join(awards[:3])}"
        )
    if not highlights:
        highlights = [
            "The structure is basically complete; keep adding skills and project highlights."
            if english
            else "结构基本完整，可继续补充技能与项目亮点"
        ]

    strongest = max(dims, key=lambda key: dims[key][0])
    weakest = min(dims, key=lambda key: dims[key][0])
    if english:
        summary = (
            f"Overall resume score {overall}; {labels[strongest]} is the strongest "
            f"({dims[strongest][0]} pts). Prioritize improving {labels[weakest]}."
        )
    else:
        summary = (
            f"简历综合得分 {overall} 分，"
            f"{DIMENSION_LABELS[strongest]}表现最好（{dims[strongest][0]} 分），"
            f"建议优先改进{DIMENSION_LABELS[weakest]}。"
        )

    return {
        "overall_score": overall,
        "dimensions": dimensions,
        "dimension_labels": labels,
        "strengths": strengths,
        "weaknesses": weaknesses,
        "highlights": highlights,
        "summary": summary,
        "engine": "rule",
        "language": "en" if english else "zh",
    }
