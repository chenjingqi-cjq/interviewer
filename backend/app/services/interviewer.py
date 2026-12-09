"""出题改写、单题评分、追问触发与总结报告。"""

from __future__ import annotations

import math
import re

from ..db import db_session, loads
from ..services import llm
from ..services.question_bank import job_family_of, pick_questions
from ..services.resume_parser import match_skills

# 报告六维评分：专业能力、逻辑思维、表达沟通、岗位匹配、应变追问、职业素养。
DIMENSIONS = [
    ("professional", "专业能力"),
    ("logic", "逻辑思维"),
    ("expression", "表达沟通"),
    ("job_match", "岗位匹配"),
    ("adaptability", "应变追问"),
    ("professionalism", "职业素养"),
]
DIMENSION_NAMES = dict(DIMENSIONS)

# 报告模块默认全开，保证旧报告与未配置规则时行为不变。
DEFAULT_REPORT_MODULES = {
    "overview": True,
    "dimensions": True,
    "questions": True,
    "suggestions": True,
    "knowledge_points": True,
    "playback": True,
}


def _active_scoring_rule() -> dict:
    """读取当前启用的评分规则；不可用时返回空配置（调用方回退默认）。"""
    try:
        with db_session() as conn:
            row = conn.execute(
                "SELECT * FROM scoring_rules WHERE is_active = 1 "
                "ORDER BY id DESC LIMIT 1"
            ).fetchone()
    except Exception:
        return {}
    if row is None:
        return {}
    weights = loads(row["dimension_weights_json"], {}) or {}
    modules = loads(row["report_modules_json"], {}) or {}
    return {"weights": weights, "modules": modules}

# 题目仍按原五维存储，展示时映射到六维，避免历史数据失效。
QUESTION_DIMENSION_LABELS = {
    "motivation": "岗位匹配",
    "project_depth": "专业能力",
    "technical_depth": "专业能力",
    "communication": "表达沟通",
    "problem_solving": "逻辑思维",
}

# 每个题目类别对应六维中的主维度；追问统一计入「应变追问」。
CATEGORY_TO_DIMENSION = {
    "self_intro": "professionalism",
    "project": "professional",
    "technical": "professional",
    "design": "professional",
    "collab": "expression",
    "problem_solving": "logic",
    "motivation": "job_match",
}
LEGACY_TO_DIMENSION = {
    "motivation": "job_match",
    "project_depth": "professional",
    "technical_depth": "professional",
    "communication": "expression",
    "problem_solving": "logic",
}

_SCENE_KEYWORDS = [
    "项目", "背景", "角色", "难点", "方案", "选型", "性能", "并发", "缓存",
    "数据库", "索引", "消息", "队列", "接口", "鉴权", "安全", "排期", "分歧",
    "协作", "排查", "监控", "日志", "数据", "测试", "上线", "复盘", "规划",
    "学习", "离职", "选择", "架构", "流程", "策略", "结果", "指标",
]
_SOLUTION_KEYWORDS = [
    "方案", "取舍", "原理", "架构", "设计", "实现", "优化", "原因",
    "因为", "权衡", "对比", "流程", "机制", "拆解", "分层",
]
_ROLE_KEYWORDS = ["负责", "主导", "参与", "牵头", "设计", "实现", "推动", "owner", "Owner"]
_QUANT_RE = re.compile(
    r"\d+(?:\.\d+)?\s*(?:%|％|万|倍|人天|人|QPS|qps|ms|毫秒|秒)"
)
_TECH_TERMS = [
    "缓存", "数据库", "接口", "并发", "性能", "微服务", "分布式", "索引",
    "消息队列", "容器", "网关", "事务", "锁", "熔断", "限流", "重试",
    "监控", "日志", "订单", "支付", "用户", "权限", "搜索", "推荐", "秒杀",
]
# 水生医学类回答中的常见名词，用于触发 domain = aquatic 的追问。
_AQUATIC_TECH_TERMS = [
    "水质", "氨氮", "亚硝酸盐", "溶解氧", "pH", "水温", "盐度", "病原",
    "细菌", "病毒", "寄生虫", "疫苗", "饲料", "投喂", "药敏", "渔药", "兽药",
    "休药期", "检疫", "检疫检验", "养殖", "池塘", "苗种", "育苗", "藻类",
    "浮游", "生物安全", "消毒", "病理", "疫病", "水华", "PCR",
    # 疾病诊断与检测专项
    "出血病", "白斑综合征", "气单胞菌", "链球菌", "小瓜虫", "指环虫", "锚头鳋",
    "水霉", "剖检", "切片", "细胞培养", "耐药", "藻毒素", "赤潮", "免疫",
    "抗体", "隔离", "消毒剂",
]

_FOLLOW_UP_TEMPLATES = {
    "technical": "你提到「{term}」，请进一步说明它的实现原理以及你在项目中如何落地。",
    "design": "针对「{term}」，如果数据量或并发量提升 10 倍，你会如何调整设计方案？",
    "project": "你提到「{term}」，请结合具体场景说明你当时的技术方案与取舍。",
    "problem_solving": "针对「{term}」，你会如何验证问题根因并避免再次发生？",
    "collab": "你提到「{term}」，请具体说明你当时承担的角色和关键做法。",
    "default": "你提到「{term}」，能具体说明你在其中承担的角色和关键做法吗？",
}
_AQUATIC_FOLLOW_UP_TEMPLATES = {
    "technical": "你提到「{term}」，请说明具体的诊断依据与处置流程。",
    "design": "针对「{term}」，请补充该场景下的操作步骤与风险控制。",
    "project": "你提到「{term}」，请结合具体场景说明你的处置过程与最终结果。",
    "problem_solving": "针对「{term}」，请补充该场景下的操作步骤与风险控制。",
    "collab": "你提到「{term}」，请具体说明你当时承担的角色和关键做法。",
    "default": "你提到「{term}」，请补充该场景下的操作步骤与风险控制。",
}

_SUGGESTION_TEMPLATES = {
    "professional": "补强专业能力：围绕一个项目讲清关键原理、边界条件与性能取舍。",
    "logic": "训练逻辑思维：按「现象—假设—验证—修复—复盘」完整描述一次问题处理。",
    "expression": "优化表达结构：先给结论，再用「首先/其次/最后」展开关键细节。",
    "job_match": "补充岗位匹配说明：用 2–3 个具体理由说明你为什么选择这个岗位和团队。",
    "adaptability": "提升应变能力：针对追问先正面回应质疑，再补充证据或反例。",
    "professionalism": "体现职业素养：用一次真实协作或复盘案例说明你的责任边界与规范意识。",
}
_GENERIC_SUGGESTIONS = [
    "补充量化成果，用数据说明你的贡献。",
    "精简表达结构，养成先结论后细节的习惯。",
    "补充失败复盘，说明你从问题中得到的改进。",
]

_QUESTION_SYSTEM = (
    "你是资深技术面试官，请把给定题目改写得更有针对性，保持原意与类别不变，"
    "并保持题目所属岗位方向（IT 类或水生医学类）的术语，不要引入其他行业词汇，"
    "不要新增题目，不要改变题号数量。"
)
_QUESTION_SCHEMA = '{"questions": [{"idx": 1, "text": "改写后的题目"}]}'

_ANSWER_SYSTEM = (
    "你是严格但公正的面试评分官。请根据题目与回答，按相关性 30、深度 30、"
    "结构 20、证据 20 四个维度评分，并给出具体优点与改进建议。"
)
_ANSWER_SCHEMA = (
    '{"score": 0-100 的整数, "strengths": ["至少 1 条"], '
    '"improvements": ["至少 1 条"], "follow_up_text": "追问或 null"}'
)

_REPORT_SYSTEM = (
    "你是面试复盘专家。请基于维度得分与作答情况，给出客观、具体、可执行的中文反馈。"
)
_REPORT_SCHEMA = (
    '{"strengths": ["2 条优势"], "weaknesses": ["2 条短板"], '
    '"suggestions": ["恰好 3 条改进建议"]}'
)


def _dedupe(items: list[str]) -> list[str]:
    seen = set()
    result = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            result.append(item)
    return result


def _round_half_up(value: float) -> int:
    """按“四舍五入”取整（避免 Python 内置 round 的银行家舍入）。"""
    return int(math.floor(value + 0.5))


def _question_keywords(question: dict) -> list[str]:
    text = question.get("text") or ""
    keywords = list(match_skills(text))
    keywords.extend(word for word in _SCENE_KEYWORDS if word in text)
    keywords.extend(re.findall(r"「([^」]{1,30})」", text))
    return _dedupe(keywords)


def _score_rule(question: dict, answer: str) -> dict:
    text = answer.strip()
    length = len(text)
    lowered = text.lower()

    keywords = _question_keywords(question)
    hits = sum(1 for keyword in keywords if keyword.lower() in lowered)
    if length < 20:
        relevance = 15
    elif keywords:
        if hits >= 3:
            relevance = 30
        elif hits == 2:
            relevance = 26
        elif hits == 1:
            relevance = 20
        else:
            relevance = 12
    else:
        relevance = 30 if length >= 80 else (28 if length >= 50 else 20)

    if length < 20:
        depth = 8
    elif length >= 110:
        depth = 30 if any(word in text for word in _SOLUTION_KEYWORDS) else 24
    elif length >= 70:
        depth = 20
    elif length >= 40:
        depth = 16
    else:
        depth = 8

    has_sequence = any(word in text for word in ("首先", "其次", "最后", "第一", "第二", "第三"))
    bullet_count = len(
        re.findall(r"^(?:[-•*]|\d{1,2}[.、)]|①|②|③)", answer, re.M)
    )
    nonempty_lines = len([line for line in answer.splitlines() if line.strip()])
    sentence_count = len(re.findall(r"[。！？!?；;]", answer))
    clause_count = len([part for part in re.split(r"[，,。！？!?；;]", answer) if part.strip()])
    if has_sequence or bullet_count >= 3:
        structure = 20
    elif bullet_count >= 1 or nonempty_lines >= 2:
        structure = 14
    elif sentence_count >= 3 or clause_count >= 4:
        structure = 12
    elif sentence_count >= 2 or clause_count >= 2:
        structure = 8
    else:
        structure = 5

    has_quant = bool(_QUANT_RE.search(text))
    has_role = any(word in text for word in _ROLE_KEYWORDS)
    evidence = 20 if (has_quant and has_role) else (14 if (has_quant or has_role) else 0)

    score = max(0, min(100, relevance + depth + structure + evidence))

    strengths = []
    if relevance >= 24:
        strengths.append("回答紧扣题目，覆盖了关键要点")
    elif relevance >= 15:
        strengths.append("对题目有基本回应")
    if depth >= 24:
        strengths.append("技术细节与实现思路较完整")
    elif depth >= 16:
        strengths.append("有一定的展开说明")
    if structure >= 20:
        strengths.append("表达结构清晰，层次分明")
    elif structure >= 12:
        strengths.append("表达有一定条理")
    if evidence >= 20:
        strengths.append("有量化结果和明确职责")
    elif evidence >= 10:
        strengths.append("提到了具体角色或数据")
    strengths = _dedupe(strengths)[:3] or ["回答态度积极，内容完整"]

    improvements = []
    if relevance < 20:
        improvements.append("回答与题目关键词关联不足，建议先直接回应问题核心。")
    if depth < 24:
        improvements.append("对方案、取舍或原理展开不足，建议补充实现细节与思考过程。")
    if structure < 20:
        improvements.append("建议用「首先/其次/最后」或分点组织回答，提升条理。")
    if evidence < 20:
        improvements.append("缺少量化结果或明确角色，建议补充数据与你的具体贡献。")
    if length < 120:
        improvements.append("回答篇幅偏短，建议补充一个完整案例。")
    improvements = _dedupe(improvements)[:3] or ["整体表达尚可，可继续补充细节。"]

    return {
        "score": score,
        "strengths": strengths,
        "improvements": improvements,
        "relevance": relevance,
        "depth": depth,
        "structure": structure,
        "evidence": evidence,
    }


def _extract_tech_terms(question: dict, answer: str) -> list[str]:
    terms = list(match_skills(answer))
    for name in re.findall(r"「([^」]{1,30})」", question.get("text") or ""):
        if name in answer:
            terms.append(name)
    terms.extend(term for term in _TECH_TERMS if term in answer)
    terms.extend(term for term in _AQUATIC_TECH_TERMS if term in answer)
    return _dedupe(terms)


# 压力模式第一轮追问：质疑作答的空泛之处。
_STRESS_FOLLOW_UP_TEMPLATES = {
    "technical": "你提到「{term}」，这个说法太笼统——请给出具体实现细节或判定数据，否则只能认为你没有真正做过。",
    "design": "围绕「{term}」，你的方案最容易被攻击的弱点是什么？请正面回答，不要回避。",
    "project": "你提到「{term}」，但数据在哪里？请给出可验证的量化结果，否则只能算团队的成果而不是你的。",
    "problem_solving": "针对「{term}」，如果你的根因判断错了，代价是什么？你凭什么确定排查优先级？",
    "collab": "你提到「{term}」，这听起来像套话。请说一个真实冲突场景，以及你当时的原话和行动。",
    "default": "你提到「{term}」，请用实例证明这不是背出来的答案。",
}

# 压力模式第二轮追问：连续施压，要求自证。
_STRESS_FOLLOW_UP2_TEMPLATES = [
    "我仍然不完全信服。关于「{term}」，请说出一次你判断失误或方案失败的经历，以及代价是什么。",
    "如果我现在质疑「{term}」的结论，你能拿出什么证据反驳我？请给出具体数据或案例。",
    "关于「{term}」，你的回答和教科书差不多。请讲一个只有真正做过的人才知道的细节。",
]

# 标准模式第二轮追问：继续深挖依据与边界，保持追问强度但不施压。
_STANDARD_FOLLOW_UP2_TEMPLATES = [
    "关于「{term}」，请再具体一点：你当时的判断依据是什么？换一种方案会有什么差异？",
    "你提到「{term}」，请补充一个可验证的细节，说明你如何确认方案确实有效。",
    "围绕「{term}」，请说明你踩过的坑，以及后来如何规避同类问题。",
]

# 追问缺口分类：缺证据 / 缺结构 / 缺深度 / 缺岗位匹配。
GAP_LABELS = {
    "evidence": "缺证据",
    "structure": "缺结构",
    "depth": "缺深度",
    "job_match": "缺岗位匹配",
}
_GAP_REASONS = {
    "evidence": "回答缺少量化结果或明确角色",
    "structure": "回答缺少清晰层次与结构",
    "depth": "回答对原理与取舍展开不足",
    "job_match": "回答与题目及岗位要求关联不足",
}


def classify_gap(question: dict, answer: str, rule: dict | None = None) -> str:
    """按评分四维的最短板识别追问缺口类型。"""
    scores = rule if isinstance(rule, dict) else _score_rule(question, answer)
    evidence = float(scores.get("evidence") or 0)
    structure = float(scores.get("structure") or 0)
    depth = float(scores.get("depth") or 0)
    relevance = float(scores.get("relevance") or 0)
    if evidence < 12:
        return "evidence"
    if structure < 12:
        return "structure"
    if depth < 18:
        return "depth"
    if relevance < 15:
        return "job_match"
    ratios = {
        "evidence": evidence / 20,
        "structure": structure / 20,
        "depth": depth / 30,
        "job_match": relevance / 30,
    }
    return min(ratios, key=ratios.get)


def gap_detail(gap: str) -> dict:
    return {
        "gap": gap,
        "gap_label": GAP_LABELS.get(gap, ""),
        "reason": _GAP_REASONS.get(gap, ""),
    }


def _follow_up_template(question: dict, mode: str = "normal") -> str:
    if mode == "stress":
        templates = _STRESS_FOLLOW_UP_TEMPLATES
    elif (question.get("domain") or "it") == "aquatic":
        templates = _AQUATIC_FOLLOW_UP_TEMPLATES
    else:
        templates = _FOLLOW_UP_TEMPLATES
    return templates.get(question.get("category", ""), templates["default"])


def _build_follow_up(
    question: dict,
    answer: str,
    score: int,
    mode: str = "normal",
    rule: dict | None = None,
) -> dict | None:
    if score >= 70 or not answer.strip():
        return None
    terms = _extract_tech_terms(question, answer)
    if not terms:
        return None
    gap = classify_gap(question, answer, rule)
    template = _follow_up_template(question, mode)
    return {
        "text": template.format(term=terms[0]),
        "dimension": question.get("dimension"),
        **gap_detail(gap),
    }


SHORT_FOLLOW_UP_TEXT = "能具体讲讲你刚才提到的做法吗？比如当时的背景、你的具体动作和结果。"


def build_short_follow_up(question: dict, answer: str = "") -> dict:
    """极速模式：回答过短但没有可追问术语时，用类别模板追问具体做法。"""
    gap = classify_gap(question, answer)
    return {
        "text": SHORT_FOLLOW_UP_TEXT,
        "dimension": question.get("dimension"),
        **gap_detail(gap),
    }


def build_second_follow_up(
    question: dict, follow_up_answer: str, mode: str = "normal"
) -> dict | None:
    """第二轮追问：压力模式继续施压，标准模式继续深挖依据与边界。"""
    if not (follow_up_answer or "").strip():
        return None
    terms = _extract_tech_terms(question, follow_up_answer)
    if not terms:
        return None
    templates = (
        _STRESS_FOLLOW_UP2_TEMPLATES if mode == "stress" else _STANDARD_FOLLOW_UP2_TEMPLATES
    )
    template = templates[int(question.get("idx") or 0) % len(templates)]
    gap = classify_gap(question, follow_up_answer)
    return {
        "text": template.format(term=terms[0]),
        "dimension": question.get("dimension"),
        **gap_detail(gap),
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


def _validate_llm_answer(
    data: dict, question: dict, answer: str, mode: str = "normal"
) -> dict:
    if not isinstance(data, dict):
        raise llm.LLMFallback("invalid_shape")
    score_value = _as_number(data.get("score"))
    if score_value is None or not 0 <= score_value <= 100:
        raise llm.LLMFallback("invalid_score")
    strengths = data.get("strengths")
    improvements = data.get("improvements")
    if not isinstance(strengths, list) or not all(isinstance(item, str) and item.strip() for item in strengths):
        raise llm.LLMFallback("invalid_strengths")
    if not isinstance(improvements, list) or not all(isinstance(item, str) and item.strip() for item in improvements):
        raise llm.LLMFallback("invalid_improvements")
    score = int(round(score_value))
    follow_up_text = data.get("follow_up_text")
    if not isinstance(follow_up_text, str) or not follow_up_text.strip():
        follow_up_text = None
    if score < 70:
        follow_up = (
            {"text": follow_up_text.strip(), "dimension": question.get("dimension")}
            if follow_up_text
            else _build_follow_up(question, answer, score, mode)
        )
    else:
        follow_up = None
    return {
        "score": score,
        "strengths": _dedupe([item.strip() for item in strengths])[:3],
        "improvements": _dedupe([item.strip() for item in improvements])[:3],
        "follow_up": follow_up,
        "engine": llm.engine_name(),
    }


def evaluate_answer(question: dict, answer: str, mode: str = "normal") -> dict:
    rule = _score_rule(question, answer)
    rule_result = {
        "score": rule["score"],
        "strengths": rule["strengths"],
        "improvements": rule["improvements"],
        "follow_up": _build_follow_up(
            question, answer, rule["score"], mode, rule=rule
        ),
        "engine": "fallback",
    }
    user_prompt = (
        f"题目类别：{question.get('category')}\n"
        f"题目：{question.get('text')}\n"
        f"作答提示：{question.get('hint') or '无'}\n"
        f"候选人回答：\n{answer}"
    )
    try:
        data = llm.complete_json(
            _ANSWER_SYSTEM, user_prompt, _ANSWER_SCHEMA, stage="answer_scoring",
            interview_id=question.get("interview_id"),
        )
        result = _validate_llm_answer(data, question, answer, mode)
        # LLM 只给追问文本，缺口分类沿用规则四维评分补全，保证前端展示一致。
        follow_up = result.get("follow_up")
        if follow_up and not follow_up.get("gap"):
            follow_up.update(gap_detail(classify_gap(question, answer, rule)))
        return result
    except llm.LLMFallback as exc:
        llm.log_fallback("answer_scoring", exc.reason)
        return rule_result


def generate_questions(
    parsed: dict,
    jd_text: str,
    count: int,
    domain: str = "it",
    mode: str = "normal",
    difficulty: str = "adaptive",
    focus_knowledge: str = "",
    user_id: int | None = None,
    company_pack: dict | None = None,
    job_title: str = "",
) -> tuple[list[dict], str]:
    questions = pick_questions(
        parsed, jd_text, count, domain=domain, mode=mode, difficulty=difficulty,
        focus_knowledge=focus_knowledge, user_id=user_id,
        target_skills=(company_pack or {}).get("skills"),
        job_family=job_family_of(job_title),
        industry=str((company_pack or {}).get("industry") or ""),
    )
    if not questions:
        return questions, "fallback"

    pack_lines = ""
    if company_pack:
        pack_lines = (
            f"目标公司：{company_pack.get('name')}（{company_pack.get('industry') or '未知行业'}）\n"
            f"面试官风格：{company_pack.get('style') or '标准'}\n"
            f"公司重点技能：{'、'.join(company_pack.get('skills') or []) or '未指定'}\n"
        )
    user_prompt = (
        f"候选人技能：{'、'.join(parsed.get('skills') or []) or '未识别'}\n"
        f"岗位方向：{'水生医学类' if domain == 'aquatic' else 'IT类'}\n"
        f"本场聚焦知识点：{focus_knowledge or '无'}\n"
        f"{pack_lines}"
        f"岗位 JD：{(jd_text or '')[:2000]}\n\n"
        "原题目：\n"
        + "\n".join(
            f"{index}. [{question['category']}] {question['text']}"
            for index, question in enumerate(questions, start=1)
        )
    )
    try:
        data = llm.complete_json(
            _QUESTION_SYSTEM, user_prompt, _QUESTION_SCHEMA, stage="question_generation"
        )
        items = data.get("questions") if isinstance(data, dict) else None
        if not isinstance(items, list) or len(items) != len(questions):
            raise llm.LLMFallback("invalid_questions")
        rewritten = []
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get("text"), str) or not item["text"].strip():
                raise llm.LLMFallback("invalid_questions")
            rewritten.append(item["text"].strip())
        for question, text in zip(questions, rewritten):
            question["text"] = text
        return questions, llm.engine_name()
    except llm.LLMFallback as exc:
        llm.log_fallback("question_generation", exc.reason)
        return questions, "fallback"


def preview_questions(
    parsed: dict,
    jd_text: str,
    count: int,
    domain: str = "it",
    mode: str = "normal",
    difficulty: str = "adaptive",
    focus_knowledge: str = "",
    user_id: int | None = None,
    company_pack: dict | None = None,
    job_title: str = "",
) -> tuple[list[dict], str]:
    """预览专用：只做本地抽题，不调用改写，便于快速展示蓝图。"""
    questions = pick_questions(
        parsed, jd_text, count, domain=domain, mode=mode, difficulty=difficulty,
        focus_knowledge=focus_knowledge, user_id=user_id,
        target_skills=(company_pack or {}).get("skills"),
        job_family=job_family_of(job_title),
        industry=str((company_pack or {}).get("industry") or ""),
    )
    return questions, "fallback"


def _suggestions(dimension_scores: dict[str, int]) -> list[str]:
    ranked = sorted(DIMENSIONS, key=lambda item: dimension_scores.get(item[0], 0))
    suggestions = []
    for key, _name in ranked[:2]:
        template = _SUGGESTION_TEMPLATES.get(key)
        if template:
            suggestions.append(template)
    suggestions.extend(_GENERIC_SUGGESTIONS)
    return _dedupe(suggestions)[:3]


def _hire_verdict(total: int) -> str:
    if total >= 80:
        return "strong_hire"
    if total >= 65:
        return "hire"
    if total >= 50:
        return "hold"
    return "no_hire"


def _weighted_total(
    dimension_scores: dict[str, int], weights: dict
) -> int | None:
    """按六维权重计算总分；权重缺失或非法时返回 None 表示回退默认。"""
    if not isinstance(weights, dict) or not weights:
        return None
    total = 0.0
    weight_sum = 0.0
    for key, value in weights.items():
        if key not in dimension_scores:
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        if value < 0:
            return None
        total += dimension_scores[key] * float(value)
        weight_sum += float(value)
    if weight_sum <= 0:
        return None
    return _round_half_up(total / weight_sum)


def _validate_llm_report(data: dict) -> tuple[list[str], list[str], list[str]]:
    if not isinstance(data, dict):
        raise llm.LLMFallback("invalid_shape")
    strengths = data.get("strengths")
    weaknesses = data.get("weaknesses")
    suggestions = data.get("suggestions")
    for field, value, minimum in (
        ("strengths", strengths, 2),
        ("weaknesses", weaknesses, 2),
        ("suggestions", suggestions, 3),
    ):
        if not isinstance(value, list) or len(value) < minimum:
            raise llm.LLMFallback(f"invalid_{field}")
        if not all(isinstance(item, str) and item.strip() for item in value):
            raise llm.LLMFallback(f"invalid_{field}")
    return (
        _dedupe([item.strip() for item in strengths])[:2],
        _dedupe([item.strip() for item in weaknesses])[:2],
        _dedupe([item.strip() for item in suggestions])[:3],
    )


def question_dimension(question: dict) -> str:
    """把题目类别 / 旧五维映射到六维主维度。"""
    category = question.get("category") or ""
    if category in CATEGORY_TO_DIMENSION:
        return CATEGORY_TO_DIMENSION[category]
    return LEGACY_TO_DIMENSION.get(question.get("dimension") or "", "professional")


def _report_evidence_lines(questions: list[dict]) -> str:
    """把逐题得分、追问缺口、知识点标签与作答摘录拼成报告提示词证据块。"""
    lines = []
    for index, question in enumerate(questions, start=1):
        if question.get("answer_score") is None:
            continue
        tags = "、".join(str(tag) for tag in (question.get("skill_tags") or []))
        topic = tags or question.get("category_label") or question.get("category") or "综合能力"
        number = question.get("idx") or index
        line = f"第{number}题（{topic}）得分 {int(question['answer_score'])}"
        follow_bits = []
        for key, label in (("follow_up", "追问"), ("follow_up2", "追问2")):
            item = question.get(key) or {}
            if item.get("score") is None:
                continue
            gap = item.get("gap_label") or item.get("gap") or ""
            follow_bits.append(
                f"{label} {int(item['score'])} 分" + (f"（{gap}）" if gap else "")
            )
        if follow_bits:
            line += "；" + "；".join(follow_bits)
        excerpt = re.sub(r"\s+", " ", str(question.get("answer_text") or "")).strip()
        if excerpt:
            line += f"；作答摘录：{excerpt[:80]}"
        lines.append(line)
    return "\n".join(lines) or "无"


def build_report(
    interview: dict, questions: list[dict], context: dict | None = None
) -> dict:
    answered = [q for q in questions if q.get("answer_score") is not None]
    answered_count = len(answered)
    total = interview.get("question_total") or len(questions)

    entries: list[tuple[str, int]] = []
    evidence = {key: 0 for key, _name in DIMENSIONS}
    for question in answered:
        dimension = question_dimension(question)
        entries.append((dimension, int(question["answer_score"])))
        evidence[dimension] += 1
        # 追问考察临场应变，单独计入「应变追问」。
        for value in (question.get("follow_up_score"), question.get("follow_up2_score")):
            if value is not None:
                entries.append(("adaptability", int(value)))
                evidence["adaptability"] += 1

    total_score = (
        _round_half_up(sum(score for _dimension, score in entries) / len(entries))
        if entries
        else 0
    )

    dimension_scores: dict[str, int] = {}
    for key, _name in DIMENSIONS:
        values = [score for dimension, score in entries if dimension == key]
        dimension_scores[key] = (
            _round_half_up(sum(values) / len(values)) if values else total_score
        )

    # 评分规则：启用规则的六维权重参与总分计算；字段缺失或非法时回退原有等权汇总。
    rule = _active_scoring_rule()
    weighted_total = _weighted_total(dimension_scores, rule.get("weights") or {})
    if weighted_total is not None:
        total_score = weighted_total
    modules = {**DEFAULT_REPORT_MODULES, **(rule.get("modules") or {})}

    ranked_desc = sorted(DIMENSIONS, key=lambda item: dimension_scores[item[0]], reverse=True)
    ranked_asc = sorted(DIMENSIONS, key=lambda item: dimension_scores[item[0]])
    strengths = [
        f"{name}表现最好（{dimension_scores[key]} 分）" for key, name in ranked_desc[:2]
    ]
    top_keys = {key for key, _name in ranked_desc[:2]}
    weakness_pool = [item for item in ranked_asc if item[0] not in top_keys]
    weaknesses = [
        f"{name}相对薄弱（{dimension_scores[key]} 分）"
        for key, name in weakness_pool[:2]
    ]
    suggestions = _suggestions(dimension_scores)
    if not modules.get("suggestions", True):
        suggestions = []

    extra = {}
    if context:
        extra = {
            "job_match": context.get("job_match"),
            "knowledge_points": context.get("knowledge_points"),
        }
    extra["evidence"] = evidence
    extra["dimension_labels"] = dict(DIMENSIONS)
    extra["modules"] = modules

    result = {
        "interview_id": interview.get("id"),
        "total_score": total_score,
        "dimension_scores": dimension_scores,
        "strengths": strengths,
        "weaknesses": weaknesses,
        "suggestions": suggestions,
        "hire_verdict": _hire_verdict(total_score),
        "answered_count": answered_count,
        "question_total": total,
        "engine": "fallback",
        "extra": extra,
    }

    user_prompt = (
        f"总分：{total_score}\n"
        f"已答题目：{answered_count}/{total}\n"
        f"维度得分：{dimension_scores}\n"
        f"规则引擎给出的优势：{strengths}\n"
        f"规则引擎给出的短板：{weaknesses}\n"
        "逐题证据（含知识点标签、追问得分与缺口、作答摘录）：\n"
        f"{_report_evidence_lines(answered)}\n"
        "请结合逐题证据，输出更具体、可执行的优势、短板与建议；"
        "建议必须指向可操作的下一步，并尽量引用题目或追问中的证据。"
    )
    try:
        data = llm.complete_json(
            _REPORT_SYSTEM, user_prompt, _REPORT_SCHEMA, stage="report_summary",
            interview_id=interview.get("id"),
        )
        llm_strengths, llm_weaknesses, llm_suggestions = _validate_llm_report(data)
        result.update(
            {
                "strengths": llm_strengths,
                "weaknesses": llm_weaknesses,
                "suggestions": llm_suggestions,
                "engine": llm.engine_name(),
            }
        )
    except llm.LLMFallback as exc:
        llm.log_fallback("report_summary", exc.reason)
    return result
