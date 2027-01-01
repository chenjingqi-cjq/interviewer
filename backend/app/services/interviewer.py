"""出题改写、单题评分、追问触发与总结报告。"""

from __future__ import annotations

import math
import re
import unicodedata
from hashlib import sha256
from difflib import SequenceMatcher

from ..db import db_session, loads
from ..services import llm
from ..services.question_bank import (
    NEAR_DUPLICATE_JACCARD,
    _question_signature,
    job_family_of,
    pick_questions,
)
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
_ROLE_FALSE_POSITIVES = re.compile(r"认真负责|积极负责|高度负责|负责人|负责任")
_QUANT_RE = re.compile(
    r"\d+(?:\.\d+)?\s*(?:%|％|万|倍|人天|人|QPS|qps|ms|毫秒|秒)"
)
_OUTCOME_RE = re.compile(
    r"提升|提高|降低|下降|减少|缩短|节省|增长|增加|达到|达成|"
    r"成功率|准确率|召回率|转化率|留存率|可用性|吞吐|故障率|响应时间|成本|效率|收益|"
    r"从.{1,12}(?:到|至)"
)
_FILLER_RE = re.compile(r"差不多|大概吧|可能吧|随便|都行|不知道|说不清|就这样|嗯{2,}")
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

_SUGGESTION_TEMPLATES_EN = {
    "professional": "Strengthen depth: walk through the principles, boundary conditions and trade-offs of one project.",
    "logic": "Practice structured reasoning: describe one issue as symptom → hypothesis → verification → fix → review.",
    "expression": "Tighten your structure: lead with the conclusion, then support it with two or three concrete details.",
    "job_match": "Make the role fit explicit: give two or three specific reasons why this role and team are the right match.",
    "adaptability": "Improve follow-up handling: answer the challenge directly first, then support it with evidence or a counter-example.",
    "professionalism": "Show professionalism: use one real collaboration or review case to explain your ownership and standards.",
}
_GENERIC_SUGGESTIONS_EN = [
    "Quantify your impact with concrete numbers.",
    "Lead with the conclusion, then add the details.",
    "Include one failure and what you changed afterwards.",
]

_QUESTION_SYSTEM = (
    "你是资深技术面试官，请对每道原题，结合候选人的经历与岗位场景，生成一道自然、具体的面试题。"
    "如果题目标注了知识点，就以该知识点为考察目标；若标为无，则保持原题的考查目标。"
    "可以重构场景，不要只做同义词替换；保持类别不变，"
    "并保持题目所属岗位方向（IT 类或水生医学类）的术语，不要引入其他行业词汇，"
    "不要新增题目，不要改变题号数量。每条只写可直接向候选人提出的纯题目正文："
    "不得带【self_intro】等类别标签、编号、引号、Markdown 或思考过程；"
    "一道题只问一个核心问题，表述自然、具体，避免几个候选问法只换措辞。"
)
_QUESTION_SYSTEM_EN = (
    "You are a senior interviewer. For every input question, compose a natural, specific question "
    "grounded in the candidate's experience and the role. If a knowledge point is provided, use it as the "
    "assessment target; when it says none, keep the original assessment target. "
    "You may rebuild the scenario instead of only swapping synonyms. Keep the category "
    "and industry terminology, do not add new questions, and keep the number of questions unchanged. "
    "Output only the plain question text: no category labels, numbering, quotes, Markdown, or reasoning."
)
_QUESTION_SCHEMA = '{"questions": [{"idx": 1, "text": "改写后的题目"}]}'

_QUESTION_LABEL_PREFIX = re.compile(r"^\s*(?:【[^】]{1,32}】|\[[^\]]{1,32}\])\s*")
_QUESTION_PROMPT_PREFIX = re.compile(
    r"^\s*(?:题目|问题|追问|Question)\s*[0-9一二三四五六七八九十]*\s*[:：]\s*",
    re.IGNORECASE,
)
_QUESTION_NUMBER_PREFIX = re.compile(r"^\s*[0-9]{1,2}\s*[.、)）]\s*(?=[^\d\s])")


def clean_question_text(value: str) -> str:
    """Strip model markdown/labels and invisible characters from a question.

    题目正文应当只有一句可读的题面；分类字段另走 category，不把
    【self_intro】 之类的内部标签带进页面。
    """
    if not isinstance(value, str):
        return ""
    text = unicodedata.normalize("NFC", value)
    text = text.replace("\ufeff", "").replace("\u200b", "").replace("\u200c", "").replace("\u200d", "").replace("\u2060", "")
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if "```" in text:
        text = re.sub(r"^```(?:json|text)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    if "</think>" in text:
        text = text.split("</think>")[-1].strip()
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.IGNORECASE | re.DOTALL).strip()
    for _ in range(3):
        before = text
        text = _QUESTION_LABEL_PREFIX.sub("", text)
        text = _QUESTION_PROMPT_PREFIX.sub("", text)
        text = _QUESTION_NUMBER_PREFIX.sub("", text)
        text = text.strip().strip("“”\"'").strip()
        if text == before:
            break
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip()


def question_text_key(value: str) -> str:
    """Normalized key for duplicate detection (ignores punctuation/space)."""
    text = clean_question_text(value).casefold()
    return re.sub(r"[\W_]+", "", text, flags=re.UNICODE)


def question_text_is_valid(value: str, language: str = "zh") -> bool:
    text = clean_question_text(value)
    if not text or len(text) < 8 or len(text) > 600:
        return False
    if "\ufffd" in text or "```" in text or '"questions"' in text.lower():
        return False
    if "作为AI" in text or "作为人工智能" in text or "as an ai" in text.lower():
        return False
    if re.search(r"(.)\1{7,}", text):
        return False
    chinese = len(re.findall(r"[\u4e00-\u9fff]", text))
    latin = len(re.findall(r"[A-Za-z]", text))
    if _language_is_en(language):
        return text[:1].isupper() and len(text.split()) >= 5 and latin >= 20
    return chinese >= 5 and (chinese + latin) >= 8


def _questions_are_too_similar(texts: list[str]) -> bool:
    keys = [question_text_key(text) for text in texts]
    if len(set(keys)) != len(keys):
        return True
    signatures = [_question_signature(text) for text in texts]
    for i in range(len(keys)):
        for j in range(i + 1, len(keys)):
            if not keys[i] or not keys[j]:
                continue
            if SequenceMatcher(None, keys[i], keys[j]).ratio() >= 0.94:
                return True
            left, right = signatures[i], signatures[j]
            union = len(left | right)
            if union and len(left & right) / union >= NEAR_DUPLICATE_JACCARD:
                return True
    return False


def grounded_knowledge_target(question: dict) -> str:
    """Only use a mapped knowledge point when it is visibly tied to the text.

    The first knowledge-point backfill came from noisy legacy skill tags; a tag
    such as "Kotlin" on a generic stakeholder question must not drive a new
    Kotlin quiz. Non-grounded tags are simply omitted from the prompt.
    """
    name = str(question.get("knowledge_point") or "").strip()
    text = str(question.get("text") or "").casefold()
    if name and name.casefold() in text:
        return name
    return ""


_ANSWER_SYSTEM = (
    "你是严格但公正的面试评分官。请根据题目与回答，按相关性 30、深度 30、"
    "结构 20、证据 20 四个维度评分，并给出具体优点与改进建议。"
    "若给出 follow_up_text，必须引用候选人回答里的具体细节（原词、数据或例子）继续追问，"
    "不要只问泛泛的“还有呢”，也不要跳到无关话题。"
)
_ANSWER_SYSTEM_EN = (
    "You are a strict but fair interview evaluator. Score the answer on relevance (30), "
    "depth (30), structure (20) and evidence (20), then give concrete strengths and improvements. "
    "Write all feedback in English. If follow_up_text is provided, it must continue from a "
    "specific detail in the candidate's answer (their wording, number, or example), not a generic prompt."
)
_ANSWER_SCHEMA = (
    '{"score": 0-100 的整数, "strengths": ["至少 1 条"], '
    '"improvements": ["至少 1 条"], "follow_up_text": "追问或 null"}'
)

_REPORT_SYSTEM = (
    "你是面试复盘专家。请基于维度得分与作答情况，给出客观、具体、可执行的中文反馈。"
)
_REPORT_SYSTEM_EN = (
    "You are an interview review coach. Based on the dimension scores and answer evidence, "
    "write concise, specific and actionable feedback in English."
)
_REPORT_SCHEMA = (
    '{"strengths": ["2 条优势"], "weaknesses": ["2 条短板"], '
    '"suggestions": ["恰好 3 条改进建议"]}'
)

# 英文面试题库：按题目类别给出通用英文题，技术题按方向覆盖 IT / 水生医学。
_EN_QUESTIONS = {
    "it": {
        "self_intro": [
            "Please introduce yourself in about two minutes, and explain why you are a good fit for this role.",
            "Walk me through your background, focusing on the experience most relevant to this position.",
            "In one sentence, what is your strongest professional strength? Give me a concrete example.",
        ],
        "project": [
            "Walk me through your most representative project: the context, your role, and the outcome.",
            "In that project, what was the hardest problem you personally solved, and how did you approach it?",
            "What were you personally responsible for in your last major project, and how did you measure success?",
        ],
        "technical": [
            "Explain the difference between a process and a thread, and when you would choose one over the other.",
            "How would you design a REST API for a resource that supports pagination and filtering?",
            "Describe how you would troubleshoot an endpoint that suddenly became slow in production.",
        ],
        "design": [
            "Design a service that must handle ten times its current traffic. What would you change first?",
            "How would you break an ambiguous requirement into a concrete plan with clear milestones?",
            "When speed, cost and quality conflict, how do you decide what to trade off?",
        ],
        "collab": [
            "Tell me about a time you disagreed with a colleague. How did you handle it?",
            "How do you keep stakeholders aligned when priorities change mid-project?",
            "Describe a situation where you had to give difficult feedback. What did you say?",
        ],
        "problem_solving": [
            "Describe the most complex problem you have solved. How did you narrow down the root cause?",
            "Something works in testing but fails occasionally in production. How do you investigate?",
            "Tell me about a failure you owned. What did you change afterwards?",
        ],
        "motivation": [
            "Why are you interested in this role and this team?",
            "Where do you see yourself in three to five years?",
            "How do you keep learning and stay current in your field?",
        ],
    },
    "aquatic": {
        "self_intro": [
            "Please introduce yourself, focusing on your training and experience in aquatic animal health.",
            "Walk me through the experience most relevant to aquaculture or aquatic disease control.",
            "What is your strongest capability in aquatic animal disease diagnosis? Give one case as evidence.",
        ],
        "project": [
            "Walk me through one representative aquaculture or disease-control project: context, your role, and results.",
            "What was the most difficult problem in that project, such as an outbreak or water-quality crash, and how did you solve it?",
            "What did you personally contribute, and how did you measure the outcome, for example survival or mortality rate?",
        ],
        "technical": [
            "Which water-quality indicators do you monitor most closely, and what do you do when they drift out of range?",
            "Walk me through your process for diagnosing a disease outbreak in a pond.",
            "How do you decide on a treatment plan while controlling drug residues and withdrawal periods?",
        ],
        "design": [
            "Design a biosecurity plan for a shrimp farm. Which control points would you prioritise?",
            "How would you set up a monitoring and early-warning routine for a recirculating aquaculture system?",
            "How would you plan sampling and testing to confirm a suspected pathogen in a large pond?",
        ],
        "collab": [
            "Tell me about a disagreement with a farmer, lab or regulator. How did you resolve it?",
            "How do you communicate risk when the evidence is still incomplete?",
            "Describe a time you had to enforce a safety or compliance rule under pressure.",
        ],
        "problem_solving": [
            "Describe a disease case you investigated. How did you separate the primary cause from secondary factors?",
            "Mortality suddenly rises in one pond. What is your investigation order, and why?",
            "Tell me about a treatment that failed. What did you learn and change?",
        ],
        "motivation": [
            "Why do you want to work in aquatic animal health?",
            "Where do you see yourself in three to five years?",
            "How do you keep learning as diagnostics and farming methods evolve?",
        ],
    },
}
_EN_QUESTIONS_FALLBACK = {
    "self_intro": [
        "Please introduce yourself in about two minutes, and explain why you are a good fit for this role.",
        "Walk me through your background, focusing on the experience most relevant to this position.",
        "In one sentence, what is your strongest professional strength? Give me a concrete example.",
    ],
    "project": [
        "Walk me through your most representative project: the context, your role, and the outcome.",
        "What was the hardest problem you personally solved in that project, and how did you approach it?",
        "What were you personally responsible for, and how did you measure success?",
    ],
    "technical": [
        "Pick a core skill for this role and explain how you apply it in real work.",
        "How do you verify that your work is correct and reliable before it goes live?",
        "What is a common mistake people make in your field, and how do you avoid it?",
    ],
    "design": [
        "How would you break an ambiguous requirement into a concrete plan with clear milestones?",
        "If demand increased ten times, what would you change first in your approach?",
        "When speed, cost and quality conflict, how do you decide what to trade off?",
    ],
    "collab": [
        "Tell me about a time you disagreed with a colleague. How did you handle it?",
        "How do you keep stakeholders aligned when priorities change mid-project?",
        "Describe a situation where you had to give difficult feedback. What did you say?",
    ],
    "problem_solving": [
        "Describe the most complex problem you have solved. How did you narrow down the root cause?",
        "Something works in testing but fails occasionally in production. How do you investigate?",
        "Tell me about a failure you owned. What did you change afterwards?",
    ],
    "motivation": [
        "Why are you interested in this role and this team?",
        "Where do you see yourself in three to five years?",
        "How do you keep learning and stay current in your field?",
    ],
}
_EN_HINTS = {
    "self_intro": "Keep it under two minutes: present, most relevant experience, and why this role.",
    "project": "Use STAR: situation, task, action, result. Make your own contribution explicit.",
    "technical": "Start with the conclusion, then explain the principle, a real example, and the limits.",
    "design": "Clarify constraints first, then propose a layered design and the trade-offs.",
    "collab": "Describe the facts, your communication actions, and the agreed outcome.",
    "problem_solving": "Structure it as symptom, hypothesis, verification, fix, and prevention.",
    "motivation": "Focus on the role and team, and support it with specific, verifiable reasons.",
}
_EN_FOLLOW_UP = {
    "technical": "Could you go one level deeper on how that actually works in practice?",
    "design": "How would your design change if the scale or constraints were ten times larger?",
    "project": "What exactly was your contribution, and what trade-offs did you make?",
    "problem_solving": "How did you verify the root cause, and what did you change to prevent it from recurring?",
    "collab": "What was your specific role in that situation, and what did you do next?",
    "default": "Could you give me a concrete example with the situation, your actions, and the result?",
}
_EN_FOLLOW_UP2 = [
    "Let me push a little further: what evidence supports your conclusion?",
    "Can you share a detail that only someone who has actually done this would know?",
    "What would you do differently if you faced the same situation again?",
]
EN_SHORT_FOLLOW_UP_TEXT = (
    "Could you walk me through the specifics — the context, what you did, and the result?"
)
EN_CATEGORY_LABELS = {
    "self_intro": "Introduction",
    "project": "Project experience",
    "technical": "Technical fundamentals",
    "design": "Scenario design",
    "collab": "Collaboration",
    "problem_solving": "Problem solving",
    "motivation": "Motivation and plan",
}
EN_DIMENSION_LABELS = {
    "professional": "Professional skills",
    "logic": "Logical thinking",
    "expression": "Communication",
    "job_match": "Role fit",
    "adaptability": "Adaptability",
    "professionalism": "Professionalism",
    "motivation": "Role fit",
    "project_depth": "Professional skills",
    "technical_depth": "Professional skills",
    "communication": "Communication",
    "problem_solving": "Problem solving",
}
_EN_GAP_LABELS = {
    "evidence": "Missing evidence",
    "structure": "Weak structure",
    "depth": "Lacks depth",
    "job_match": "Weak role relevance",
}
_EN_GAP_REASONS = {
    "evidence": "The answer lacks quantified results or a clear personal role.",
    "structure": "The answer lacks a clear structure.",
    "depth": "The answer does not explain the principles or trade-offs deeply enough.",
    "job_match": "The answer is not clearly connected to the question or the role.",
}
_EN_SOLUTION_WORDS = (
    "because", "trade-off", "tradeoff", "architecture", "design", "algorithm",
    "optimize", "reason", "constraint", "compare", "approach", "measure",
)
_EN_ROLE_WORDS = (
    "i led", "i built", "i designed", "i implemented", "i owned", "my role",
    "i was responsible", "i drove", "i managed", "i decided",
)
_EN_SEQUENCE_WORDS = (
    "first", "second", "third", "finally", "next", "then", "lastly", "after that",
)
_EN_QUANT_RE = re.compile(
    r"\d+(?:\.\d+)?\s*(?:%|percent|x|ms|s|sec|seconds|minutes|hours|users|requests|qps|kb|mb|gb|tb|days|weeks|months)",
    re.I,
)
_EN_OUTCOME_RE = re.compile(
    r"\b(?:improved|improves|reduced|reduces|cut|increased|decreased|saved|boosted|"
    r"accelerated|shortened|raised|dropped|achieved|resulted in|led to|"
    r"success rate|accuracy|recall|conversion|retention|availability|latency|"
    r"throughput|revenue|cost|efficiency)\b|from\s+\d[^.]{0,24}?\bto\b",
    re.I,
)
_EN_FILLER_RE = re.compile(
    r"\b(?:whatever|anything works|i guess|kind of|sort of|roughly|not sure|no idea)\b",
    re.I,
)
_EN_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "you", "your", "how", "what",
    "why", "would", "could", "have", "has", "are", "was", "were", "about", "from",
    "into", "when", "where", "which", "them", "they", "their", "been", "will",
    "can", "did", "does", "not", "but", "then", "than", "there", "here", "one",
    "two", "three", "ten", "more", "most", "some", "any", "all", "also", "its",
}


def _language_is_en(language: str | None) -> bool:
    return str(language or "zh").lower() in {"en", "en-us", "bilingual", "en_zh"}


def category_label(category: str, language: str = "zh") -> str:
    if _language_is_en(language):
        return EN_CATEGORY_LABELS.get(category, category)
    from ..services.coach import CATEGORY_LABELS

    return CATEGORY_LABELS.get(category, category)


def dimension_label(dimension: str, language: str = "zh") -> str:
    if _language_is_en(language):
        return EN_DIMENSION_LABELS.get(dimension, "Overall")
    return QUESTION_DIMENSION_LABELS.get(dimension, "综合能力")


def report_dimension_names(language: str = "zh") -> dict[str, str]:
    if _language_is_en(language):
        return {key: EN_DIMENSION_LABELS.get(key, key) for key, _name in DIMENSIONS}
    return dict(DIMENSIONS)


# 题库技能标签是中文，英文模式统一映射，避免报告里出现中英混排。
_EN_SKILL_TAGS = {
    "一线经验": "Frontline experience",
    "亚硝酸盐": "Nitrite",
    "免疫": "Immunology",
    "养殖管理": "Aquaculture management",
    "兽药": "Veterinary drugs",
    "分布式": "Distributed systems",
    "分布式架构": "Distributed architecture",
    "分布式系统": "Distributed systems",
    "团队协作": "Teamwork",
    "学习能力": "Learning ability",
    "循环水养殖": "Recirculating aquaculture",
    "微服务": "Microservices",
    "性能": "Performance",
    "文件存储": "File storage",
    "权限": "Permissions",
    "检测报告": "Test reports",
    "检疫": "Quarantine",
    "水产养殖": "Aquaculture",
    "水生动物医学": "Aquatic animal medicine",
    "水生动物检疫": "Aquatic animal quarantine",
    "水质": "Water quality",
    "水质检测": "Water quality testing",
    "水质调控": "Water quality control",
    "沟通": "Communication",
    "沟通协调": "Communication & coordination",
    "沟通能力": "Communication skills",
    "流行病学": "Epidemiology",
    "消息队列": "Message queues",
    "渔药": "Fishery drugs",
    "生物安全": "Biosecurity",
    "生物统计": "Biostatistics",
    "疫病防控": "Disease prevention & control",
    "疫苗": "Vaccines",
    "病例记录": "Case records",
    "病原微生物": "Pathogenic microorganisms",
    "病原检测": "Pathogen testing",
    "病害诊断": "Disease diagnosis",
    "病理": "Pathology",
    "病理切片": "Pathology slides",
    "白斑综合征": "White spot syndrome",
    "监控": "Monitoring",
    "细胞培养": "Cell culture",
    "细菌分离": "Bacterial isolation",
    "缺陷定位": "Defect localization",
    "耐药": "Drug resistance",
    "职业规划": "Career planning",
    "育苗": "Seedling rearing",
    "苗种": "Fry",
    "药敏试验": "Drug sensitivity testing",
    "解决问题": "Problem solving",
    "调试": "Debugging",
    "资源协调": "Resource coordination",
    "跨团队协作": "Cross-team collaboration",
    "跨部门协作": "Cross-functional collaboration",
    "问题排查": "Troubleshooting",
    "项目管理": "Project management",
    "领导力": "Leadership",
    "饲料配方": "Feed formulation",
    "高并发": "High concurrency",
    "鱼病学": "Fish pathology",
    "A/B 测试": "A/B testing",
    "云架构": "Cloud architecture",
    "交互设计": "Interaction design",
    "产品培训": "Product training",
    "内容策划": "Content planning",
    "售前支持": "Pre-sales support",
    "团队管理": "Team management",
    "增长策略": "Growth strategy",
    "客户支持": "Customer support",
    "客户沟通": "Client communication",
    "工单管理": "Ticket management",
    "微信小程序": "WeChat Mini Program",
    "性能优化": "Performance optimization",
    "性能调优": "Performance tuning",
    "技术战略": "Technology strategy",
    "招投标": "Bidding and tendering",
    "故障排查": "Troubleshooting",
    "数据分析": "Data analysis",
    "方案讲解": "Solution presentation",
    "方案设计": "Solution design",
    "服务端开发": "Backend development",
    "活动策划": "Campaign planning",
    "渠道投放": "Channel campaigns",
    "用例设计": "Test case design",
    "用户研究": "User research",
    "用户访谈": "User interviews",
    "用户运营": "User operations",
    "目标检测": "Object detection",
    "短链接": "Short links",
    "秒杀": "Flash sales",
    "系统设计": "System design",
    "维度建模": "Dimensional modeling",
    "编码实现": "Implementation",
    "缺陷管理": "Defect management",
    "网络编程": "Network programming",
    "美术协作": "Art collaboration",
    "视觉设计": "Visual design",
    "计算机视觉": "Computer vision",
    "设计": "Design",
    "资源管理": "Resource management",
    "选题运营": "Topic operations",
    "部署实施": "Deployment and implementation",
    "问卷设计": "Survey design",
    "需求分析": "Requirements analysis",
    "项目交付": "Project delivery",
    "领域建模": "Domain modeling",
    "持久化": "Data persistence",
}


def _english_skill_tags(tags) -> list[str]:
    return [_EN_SKILL_TAGS.get(str(tag), str(tag)) for tag in (tags or [])]


def _english_question(question: dict, language: str, domain: str = "") -> dict:
    """把中文题面替换为英文题面；双语模式保留中文原题在提示里。"""
    key = "aquatic" if (domain or question.get("domain") or "it") == "aquatic" else "it"
    bank = _EN_QUESTIONS.get(key) or _EN_QUESTIONS_FALLBACK
    category = question.get("category") or "technical"
    items = bank.get(category) or _EN_QUESTIONS_FALLBACK[category]
    seed = int(question.get("id") or question.get("idx") or 0)
    text = items[seed % len(items)]
    original = question.get("text") or ""
    if str(language or "zh").lower() == "bilingual":
        hint = f"中文参考：{original}" if original else _EN_HINTS.get(category, "")
    else:
        hint = _EN_HINTS.get(category, "")
    return {
        **question,
        "text": text,
        "hint": hint,
        "language": language,
        "skill_tags": _english_skill_tags(question.get("skill_tags")),
    }


def apply_language(
    questions: list[dict], language: str = "zh", domain: str = ""
) -> list[dict]:
    if not _language_is_en(language):
        return questions
    return [_english_question(question, language, domain) for question in questions]


def localize_missing(
    questions: list[dict], language: str = "zh", domain: str = ""
) -> list[dict]:
    """补翻缺语言标记的题目（如覆盖校验后替换进来的中文题）。"""
    if not _language_is_en(language):
        return questions
    return [
        {
            **question,
            "skill_tags": _english_skill_tags(question.get("skill_tags")),
        }
        if question.get("language") == language
        else _english_question(question, language, domain)
        for question in questions
    ]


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


def _answer_echoes_question(question_text: str, answer: str) -> bool:
    """回答几乎只是复述题目时，不应拿题面重合度换高相关分。"""
    question_key = question_text_key(question_text)
    answer_key = question_text_key(answer)
    if len(question_key) < 8 or len(answer_key) < max(16, int(len(question_key) * 0.55)):
        return False
    if len(answer_key) > len(question_key) + max(18, int(len(question_key) * 0.35)):
        return False
    return question_key in answer_key or SequenceMatcher(None, question_key, answer_key).ratio() >= 0.86


def _score_rule(question: dict, answer: str) -> dict:
    text = answer.strip()
    length = len(text)
    lowered = text.lower()
    # "认真负责" is an attitude phrase and "技术负责人" is a job title;
    # neither is evidence that the candidate personally owned an action.
    claim_text = _ROLE_FALSE_POSITIVES.sub("", lowered)

    keywords = _question_keywords(question)
    hits = sum(1 for keyword in keywords if keyword.lower() in claim_text)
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
    has_role = any(word.lower() in claim_text for word in _ROLE_KEYWORDS)
    has_outcome = bool(_OUTCOME_RE.search(text))
    if has_role and has_quant and has_outcome:
        evidence = 20
    elif has_role and has_quant:
        evidence = 18
    elif has_role and has_outcome:
        evidence = 15
    elif has_role:
        evidence = 11
    elif has_quant and has_outcome:
        evidence = 14
    elif has_quant:
        evidence = 10
    else:
        evidence = 0

    # 有背景、个人动作和结果变化，即使没有“首先/其次”也属于完整结构。
    has_star = (
        any(cue in text for cue in ("背景", "当时", "场景", "项目中", "有一次", "接手", "上线前"))
        and has_role
        and has_outcome
    )
    if has_star and structure < 20:
        structure = 20
    echo = _answer_echoes_question(question.get("text") or "", text)
    filler_hits = len(_FILLER_RE.findall(text))
    if filler_hits >= 2:
        depth = max(8, depth - min(8, filler_hits * 2))
    if echo:
        relevance = min(relevance, 12)
        depth = min(depth, 10)
        score = min(relevance + depth + structure + evidence, 35)
    else:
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
    if evidence >= 18 and has_role and has_quant and has_outcome:
        strengths.append("有量化结果和明确职责")
        strengths.append("说明了结果变化或收益")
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
        if has_role and has_quant and not has_outcome:
            improvements.append("已有数据和角色，但缺少结果变化；建议补充前后对比或带来的影响。")
        else:
            improvements.append("缺少量化结果或明确角色，建议补充数据与你的具体贡献。")
    if echo:
        improvements.insert(0, "回答几乎复述了题目，没有给出自己的判断和经历。")
    if filler_hits >= 2 and not echo:
        improvements.insert(0, "含糊或口头禅偏多，建议用具体事实替换「差不多」「都行」这类表达。")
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
        "signals": {
            "quantified": has_quant,
            "personal_role": has_role,
            "outcome": has_outcome,
            "star": has_star,
            "echo": echo,
        },
    }


def _score_rule_en(question: dict, answer: str) -> dict:
    """英文作答的规则评分：以英文词面、结构与量化证据为主，避免中文关键词失配。"""
    text = answer.strip()
    lowered = text.lower()
    words = re.findall(r"[A-Za-z][A-Za-z'\-]+", text)
    word_count = len(words)

    question_words = {
        word
        for word in re.findall(r"[a-z][a-z'\-]{2,}", (question.get("text") or "").lower())
        if word not in _EN_STOPWORDS
    }
    answer_words = {word for word in (word.lower() for word in words) if word not in _EN_STOPWORDS}
    hits = len(question_words & answer_words)
    if word_count < 8:
        relevance = 15
    elif question_words:
        relevance = 30 if hits >= 4 else 26 if hits >= 2 else 20 if hits >= 1 else 12
    else:
        relevance = 30 if word_count >= 50 else 28 if word_count >= 30 else 20

    if word_count < 8:
        depth = 8
    elif word_count >= 40 and any(word in lowered for word in _EN_SOLUTION_WORDS):
        depth = 30
    elif word_count >= 40:
        depth = 24
    elif word_count >= 25:
        depth = 20
    elif word_count >= 15:
        depth = 16
    else:
        depth = 8

    bullet_count = len(re.findall(r"^(?:[-•*]|\d{1,2}[.)])", answer, re.M))
    sentence_count = len(re.findall(r"[.!?;]", answer))
    has_sequence = any(re.search(rf"\b{word}\b", lowered) for word in _EN_SEQUENCE_WORDS)
    if has_sequence or bullet_count >= 3:
        structure = 20
    elif bullet_count >= 1 or len([line for line in answer.splitlines() if line.strip()]) >= 2:
        structure = 14
    elif sentence_count >= 3:
        structure = 12
    elif sentence_count >= 2:
        structure = 8
    else:
        structure = 5

    has_quant = bool(_EN_QUANT_RE.search(text))
    has_role = any(phrase in lowered for phrase in _EN_ROLE_WORDS)
    has_outcome = bool(_EN_OUTCOME_RE.search(text))
    if has_role and has_quant and has_outcome:
        evidence = 20
    elif has_role and has_quant:
        evidence = 18
    elif has_role and has_outcome:
        evidence = 15
    elif has_role:
        evidence = 11
    elif has_quant and has_outcome:
        evidence = 14
    elif has_quant:
        evidence = 10
    else:
        evidence = 0

    has_star = (
        bool(re.search(r"\b(?:in my project|in a project|during|at the time|once|when i|last year)\b", lowered))
        and has_role
        and has_outcome
    )
    if has_star and structure < 20:
        structure = 20
    echo = _answer_echoes_question(question.get("text") or "", text)
    filler_hits = len(_EN_FILLER_RE.findall(lowered))
    if filler_hits >= 2:
        depth = max(8, depth - min(8, filler_hits * 2))
    if echo:
        relevance = min(relevance, 12)
        depth = min(depth, 10)
        score = min(relevance + depth + structure + evidence, 35)
    else:
        score = max(0, min(100, relevance + depth + structure + evidence))

    strengths = []
    if relevance >= 24:
        strengths.append("The answer stays focused on the question and covers the key points.")
    elif relevance >= 15:
        strengths.append("The answer gives a basic response to the question.")
    if depth >= 24:
        strengths.append("The technical detail and reasoning are fairly complete.")
    elif depth >= 16:
        strengths.append("There is some useful elaboration.")
    if structure >= 20:
        strengths.append("The answer is clearly structured and easy to follow.")
    elif structure >= 12:
        strengths.append("The answer has some logical order.")
    if evidence >= 18 and has_role and has_quant and has_outcome:
        strengths.append("Quantified results and a clear personal role are included.")
        strengths.append("The answer describes the resulting change or business impact.")
    elif evidence >= 10:
        strengths.append("A specific role or metric is mentioned.")
    strengths = _dedupe(strengths)[:3] or ["The answer is complete and engaged."]

    improvements = []
    if relevance < 20:
        improvements.append("Connect the answer more directly to the core of the question.")
    if depth < 24:
        improvements.append("Explain the approach, trade-offs and principles in more detail.")
    if structure < 20:
        improvements.append("Use a clear structure such as first / second / finally.")
    if evidence < 20:
        if has_role and has_quant and not has_outcome:
            improvements.append("You gave a metric and a role, but no outcome; add a before/after comparison or impact.")
        else:
            improvements.append("Add quantified results and make your own contribution explicit.")
    if echo:
        improvements.insert(0, "The answer mostly repeats the question; add your own judgment, actions and evidence.")
    if filler_hits >= 2 and not echo:
        improvements.insert(0, "Replace vague filler such as 'roughly' or 'whatever works' with concrete facts.")
    if word_count < 60:
        improvements.append("The answer is short; add one complete example.")
    improvements = _dedupe(improvements)[:3] or ["Overall expression is acceptable; keep adding detail."]

    return {
        "score": score,
        "strengths": strengths,
        "improvements": improvements,
        "relevance": relevance,
        "depth": depth,
        "structure": structure,
        "evidence": evidence,
        "signals": {
            "quantified": has_quant,
            "personal_role": has_role,
            "outcome": has_outcome,
            "star": has_star,
            "echo": echo,
        },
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
    if (scores.get("signals") or {}).get("echo"):
        return "job_match"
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


def gap_detail(gap: str, language: str = "zh") -> dict:
    is_en = _language_is_en(language)
    return {
        "gap": gap,
        "gap_label": (_EN_GAP_LABELS if is_en else GAP_LABELS).get(gap, ""),
        "reason": (_EN_GAP_REASONS if is_en else _GAP_REASONS).get(gap, ""),
    }


def _follow_up_template(question: dict, mode: str = "normal", language: str = "zh") -> str:
    if _language_is_en(language):
        return _EN_FOLLOW_UP.get(question.get("category", ""), _EN_FOLLOW_UP["default"])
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
    language: str = "zh",
) -> dict | None:
    if score >= 70 or not answer.strip():
        return None
    gap = classify_gap(question, answer, rule)
    template = _follow_up_template(question, mode, language)
    if _language_is_en(language):
        return {
            "text": _vary_follow_up_text(template, question, answer, language),
            "dimension": question.get("dimension"),
            **gap_detail(gap, language),
        }
    terms = _extract_tech_terms(question, answer)
    if not terms:
        return None
    return {
        "text": _vary_follow_up_text(template.format(term=terms[0]), question, answer, language),
        "dimension": question.get("dimension"),
        **gap_detail(gap, language),
    }


SHORT_FOLLOW_UP_TEXT = "能具体讲讲你刚才提到的做法吗？比如当时的背景、你的具体动作和结果。"

# 同一个缺口不必每次用同一种问法。按场次+作答指纹轮换追问角度。
_FOLLOW_UP_ANGLES_ZH = (
    "请同时说明你当时为什么这样判断。",
    "请补充一个可验证的细节，说明这个做法确实有效。",
    "如果重来一次，你会怎么调整，为什么？",
)
_FOLLOW_UP_ANGLES_EN = (
    " Also explain why you made that choice.",
    " Add a verifiable detail that shows it actually worked.",
    " What would you do differently next time, and why?",
)


def _follow_up_variant_index(question: dict, answer: str, size: int) -> int:
    seed = (
        f"{question.get('interview_id') or ''}|{question.get('idx') or 0}|"
        f"{question.get('text') or ''}|{(answer or '')[:180]}"
    )
    return int(sha256(seed.encode("utf-8")).hexdigest()[:8], 16) % max(1, size)


def _vary_follow_up_text(text: str, question: dict, answer: str, language: str) -> str:
    if _language_is_en(language):
        return text + _FOLLOW_UP_ANGLES_EN[
            _follow_up_variant_index(question, answer, len(_FOLLOW_UP_ANGLES_EN))
        ]
    return text + _FOLLOW_UP_ANGLES_ZH[
        _follow_up_variant_index(question, answer, len(_FOLLOW_UP_ANGLES_ZH))
    ]


def build_short_follow_up(question: dict, answer: str = "", language: str = "zh") -> dict:
    """极速模式：回答过短但没有可追问术语时，用类别模板追问具体做法。"""
    gap = classify_gap(question, answer)
    text = EN_SHORT_FOLLOW_UP_TEXT if _language_is_en(language) else SHORT_FOLLOW_UP_TEXT
    text = _vary_follow_up_text(text, question, answer, language)
    return {
        "text": text,
        "dimension": question.get("dimension"),
        **gap_detail(gap, language),
    }


def build_second_follow_up(
    question: dict, follow_up_answer: str, mode: str = "normal", language: str = "zh"
) -> dict | None:
    """第二轮追问：压力模式继续施压，标准模式继续深挖依据与边界。"""
    if not (follow_up_answer or "").strip():
        return None
    gap = classify_gap(question, follow_up_answer)
    if _language_is_en(language):
        template = _EN_FOLLOW_UP2[
            _follow_up_variant_index(question, follow_up_answer, len(_EN_FOLLOW_UP2))
        ]
        return {
            "text": template,
            "dimension": question.get("dimension"),
            **gap_detail(gap, language),
        }
    terms = _extract_tech_terms(question, follow_up_answer)
    if not terms:
        return None
    templates = (
        _STRESS_FOLLOW_UP2_TEMPLATES if mode == "stress" else _STANDARD_FOLLOW_UP2_TEMPLATES
    )
    template = templates[
        _follow_up_variant_index(question, follow_up_answer, len(templates))
    ]
    return {
        "text": template.format(term=terms[0]),
        "dimension": question.get("dimension"),
        **gap_detail(gap, language),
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


def follow_up_anchors_answer(text: str, answer: str) -> bool:
    """Loose semantic guard: a follow-up must pick up a detail from the answer.

    It is intentionally permissive (technical term, number, or shared phrase is
    enough); it only rejects generic "tell me more" prompts that could have
    been written before reading the answer.
    """
    if not text or not answer:
        return False
    folded_text = clean_question_text(text).casefold()
    folded_answer = clean_question_text(answer).casefold()
    for term in _extract_tech_terms({}, folded_answer):
        if term.casefold() in folded_text:
            return True
    for token in re.findall(r"[a-z][a-z0-9+#._-]{2,}|\d+(?:\.\d+)?%?", folded_answer):
        if len(token) >= 2 and token in folded_text:
            return True
    for chunk in re.findall(r"[\u4e00-\u9fff]{4,}", folded_answer):
        for start in range(len(chunk) - 3):
            if chunk[start : start + 4] in folded_text:
                return True
    return False


def evaluate_code(question: dict, code: str, language: str = "zh") -> dict:
    """代码文本评估：只看结构与边界意识，不做在线判题。"""
    is_en = _language_is_en(language)
    text = (code or "").strip()
    if not text:
        empty = (
            "No code was submitted for this question."
            if is_en
            else "本题未提交代码文本。"
        )
        return {
            "score": 0,
            "has_code": False,
            "strengths": [],
            "improvements": [empty],
            "metrics": {},
            "engine": "rule",
        }
    lines = [line for line in text.splitlines() if line.strip()]
    structure = bool(
        re.search(
            r"\b(def|function|class|fn|func|public|private|protected|return|if|for|while|try|catch|switch)\b|=>|\{",
            text,
        )
    )
    comments = bool(re.search(r"(^|\s)(#|//|/\*|\*/)", text, re.M))
    error_handling = bool(
        re.search(r"\b(try|catch|except|raise|throw|finally|rescue)\b", text, re.I)
    )
    boundary = bool(
        re.search(
            r"\b(null|none|nil|undefined|empty|len\(|length|boundary|edge|negative|overflow|zero)\b|"
            r"==\s*0|!=\s*0|<\s*0|>\s*0",
            text,
            re.I,
        )
    )
    complexity = bool(re.search(r"O\([^)]*\)|complexity|时间复杂度|空间复杂度", text, re.I))
    tests = bool(re.search(r"\b(assert|expect\(|test_|unittest|pytest)\b", text, re.I))
    loops = len(re.findall(r"\b(for|while)\b", text))
    branches = len(re.findall(r"\b(if|elif|else if|case|switch)\b", text))

    score = 20
    score += 18 if structure else 0
    score += 10 if comments else 0
    score += 14 if error_handling else 0
    score += 16 if boundary else 0
    score += 10 if complexity else 0
    score += 8 if tests else 0
    score += 8 if len(lines) >= 6 else 4 if len(lines) >= 3 else 0
    score = max(0, min(100, score))

    strengths = []
    improvements = []
    if is_en:
        if structure:
            strengths.append("The code has a clear function or control-flow structure.")
        else:
            improvements.append("Add a clear function signature and control flow so the solution is readable.")
        if error_handling:
            strengths.append("Error handling is considered.")
        else:
            improvements.append("Handle invalid input or failure paths explicitly.")
        if boundary:
            strengths.append("Boundary conditions are checked.")
        else:
            improvements.append("Check empty, null and boundary cases before the main logic.")
        if complexity:
            strengths.append("Complexity is discussed.")
        else:
            improvements.append("State the time and space complexity of your solution.")
        if len(lines) < 3:
            improvements.append("The code is too short to judge; submit the core implementation.")
    else:
        if structure:
            strengths.append("代码具备清晰的函数或控制流结构")
        else:
            improvements.append("补充函数签名与主流程，让实现可读")
        if error_handling:
            strengths.append("考虑了异常或失败分支")
        else:
            improvements.append("显式处理非法输入与异常路径")
        if boundary:
            strengths.append("覆盖了空值、边界等条件")
        else:
            improvements.append("先校验空值、越界等边界条件，再写主逻辑")
        if complexity:
            strengths.append("说明了复杂度")
        else:
            improvements.append("补充时间/空间复杂度说明")
        if len(lines) < 3:
            improvements.append("代码过短，建议提交核心实现")
    return {
        "score": score,
        "has_code": True,
        "strengths": _dedupe(strengths)[:3] or (
            ["The submission is syntactically readable." if is_en else "代码整体可读"]
        ),
        "improvements": _dedupe(improvements)[:3] or (
            ["Add one test or edge-case check." if is_en else "补充一个测试或边界校验"]
        ),
        "metrics": {
            "lines": len(lines),
            "chars": len(text),
            "loops": loops,
            "branches": branches,
            "has_error_handling": error_handling,
            "has_boundary": boundary,
            "has_complexity": complexity,
        },
        "engine": "rule",
    }


def _validate_llm_answer(
    data: dict, question: dict, answer: str, mode: str = "normal", language: str = "zh"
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
    else:
        follow_up_text = clean_question_text(follow_up_text)
        if (
            not follow_up_text
            or len(follow_up_text) < 6
            or len(follow_up_text) > 600
            or not follow_up_anchors_answer(follow_up_text, answer)
        ):
            follow_up_text = None
    if score < 70:
        follow_up = (
            {"text": follow_up_text.strip(), "dimension": question.get("dimension")}
            if follow_up_text
            else _build_follow_up(question, answer, score, mode, language=language)
        )
        if follow_up and not follow_up.get("gap"):
            rule = (
                _score_rule_en(question, answer)
                if _language_is_en(language)
                else _score_rule(question, answer)
            )
            follow_up.update(gap_detail(classify_gap(question, answer, rule), language))
    else:
        follow_up = None
    return {
        "score": score,
        "strengths": _dedupe([item.strip() for item in strengths])[:3],
        "improvements": _dedupe([item.strip() for item in improvements])[:3],
        "follow_up": follow_up,
        "engine": llm.engine_name(),
    }


def evaluate_answer(
    question: dict, answer: str, mode: str = "normal", language: str = "zh"
) -> dict:
    is_en = _language_is_en(language)
    rule = _score_rule_en(question, answer) if is_en else _score_rule(question, answer)
    rule_result = {
        "score": rule["score"],
        "strengths": rule["strengths"],
        "improvements": rule["improvements"],
        "follow_up": _build_follow_up(
            question, answer, rule["score"], mode, rule=rule, language=language
        ),
        "engine": "fallback",
    }
    if is_en:
        user_prompt = (
            f"Question category: {question.get('category')}\n"
            f"Question: {question.get('text')}\n"
            f"Hint: {question.get('hint') or 'none'}\n"
            f"Candidate answer:\n{answer}"
        )
        system_prompt = _ANSWER_SYSTEM_EN
    else:
        user_prompt = (
            f"题目类别：{question.get('category')}\n"
            f"题目：{question.get('text')}\n"
            f"作答提示：{question.get('hint') or '无'}\n"
            f"候选人回答：\n{answer}"
        )
        system_prompt = _ANSWER_SYSTEM
    try:
        data = llm.complete_json(
            system_prompt, user_prompt, _ANSWER_SCHEMA, stage="answer_scoring",
            interview_id=question.get("interview_id"),
        )
        result = _validate_llm_answer(data, question, answer, mode, language)
        # LLM 只给追问文本，缺口分类沿用规则四维评分补全，保证前端展示一致。
        follow_up = result.get("follow_up")
        if follow_up and not follow_up.get("gap"):
            follow_up.update(gap_detail(classify_gap(question, answer, rule), language))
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
    language: str = "zh",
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

    # 英文 / 双语：先落地英文题面，LLM 可用时再做一轮英文改写；不可用时保留本地英文题。
    questions = apply_language(questions, language, domain)
    return rewrite_questions(
        questions,
        parsed,
        jd_text,
        domain=domain,
        focus_knowledge=focus_knowledge,
        company_pack=company_pack,
        language=language,
    )


def rewrite_questions(
    questions: list[dict],
    parsed: dict,
    jd_text: str,
    domain: str = "it",
    focus_knowledge: str = "",
    company_pack: dict | None = None,
    language: str = "zh",
) -> tuple[list[dict], str]:
    """对已有题目做一次 LLM 改写；失败时原样返回并标记 fallback。

    抽出来是为了让「延后改写」复用同一份 prompt 与校验：创建时先落库题库原文，
    后台线程再拿这份实现回填题面，两处口径完全一致。
    """
    question_system = _QUESTION_SYSTEM_EN if _language_is_en(language) else _QUESTION_SYSTEM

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
        "原题目（类别仅作分组，不会输出到题面；标注了知识点时以其为考察目标，否则保持原题目标）：\n"
        + "\n".join(
            f"{index}. [类别：{question['category']}｜知识点：{grounded_knowledge_target(question) or '无'}] "
            f"{question['text']}"
            for index, question in enumerate(questions, start=1)
        )
    )
    try:
        schema_hint = (
            f'{{"questions": [{{"idx": 1, "text": "改写后的题目"}}]}}'
            f"（必须恰好返回 {len(questions)} 个对象，idx 从 1 到 {len(questions)}，不得合并或省略）"
        )
        data = llm.complete_json(
            question_system, user_prompt, schema_hint, stage="question_generation"
        )
        items = data.get("questions") if isinstance(data, dict) else None
        if not isinstance(items, list) or len(items) != len(questions):
            raise llm.LLMFallback("invalid_questions")
        rewritten: list[str] = []
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get("text"), str) or not item["text"].strip():
                raise llm.LLMFallback("invalid_questions")
            cleaned = clean_question_text(item["text"])
            if not question_text_is_valid(cleaned, language):
                raise llm.LLMFallback("invalid_questions")
            rewritten.append(cleaned)
        if _questions_are_too_similar(rewritten):
            raise llm.LLMFallback("duplicate_questions")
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
    language: str = "zh",
) -> tuple[list[dict], str]:
    """预览专用：只做本地抽题，不调用改写，便于快速展示蓝图。"""
    questions = pick_questions(
        parsed, jd_text, count, domain=domain, mode=mode, difficulty=difficulty,
        focus_knowledge=focus_knowledge, user_id=user_id,
        target_skills=(company_pack or {}).get("skills"),
        job_family=job_family_of(job_title),
        industry=str((company_pack or {}).get("industry") or ""),
    )
    return apply_language(questions, language, domain), "fallback"


def _suggestions(dimension_scores: dict[str, int], language: str = "zh") -> list[str]:
    ranked = sorted(DIMENSIONS, key=lambda item: dimension_scores.get(item[0], 0))
    templates = _SUGGESTION_TEMPLATES_EN if _language_is_en(language) else _SUGGESTION_TEMPLATES
    suggestions = []
    for key, _name in ranked[:2]:
        template = templates.get(key)
        if template:
            suggestions.append(template)
    suggestions.extend(
        _GENERIC_SUGGESTIONS_EN if _language_is_en(language) else _GENERIC_SUGGESTIONS
    )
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


def _report_evidence_lines(questions: list[dict], language: str = "zh") -> str:
    """把逐题得分、追问缺口、知识点标签与作答摘录拼成报告提示词证据块。"""
    is_en = _language_is_en(language)
    lines = []
    for index, question in enumerate(questions, start=1):
        if question.get("answer_score") is None:
            continue
        tags = "、".join(str(tag) for tag in (question.get("skill_tags") or []))
        topic = tags or question.get("category_label") or question.get("category") or (
            "overall" if is_en else "综合能力"
        )
        number = question.get("idx") or index
        if is_en:
            line = f"Question {number} ({topic}) scored {int(question['answer_score'])}"
        else:
            line = f"第{number}题（{topic}）得分 {int(question['answer_score'])}"
        follow_bits = []
        for key, label in (("follow_up", "追问"), ("follow_up2", "追问2")):
            item = question.get(key) or {}
            if item.get("score") is None:
                continue
            gap = item.get("gap_label") or item.get("gap") or ""
            if is_en:
                follow_bits.append(
                    f"follow-up {int(item['score'])}" + (f" ({gap})" if gap else "")
                )
            else:
                follow_bits.append(
                    f"{label} {int(item['score'])} 分" + (f"（{gap}）" if gap else "")
                )
        if follow_bits:
            line += ("; " + "; ".join(follow_bits)) if is_en else ("；" + "；".join(follow_bits))
        excerpt = re.sub(r"\s+", " ", str(question.get("answer_text") or "")).strip()
        if excerpt:
            line += f" | answer: {excerpt[:120]}" if is_en else f"；作答摘录：{excerpt[:80]}"
        lines.append(line)
    return "\n".join(lines) or ("none" if is_en else "无")


def build_report(
    interview: dict,
    questions: list[dict],
    context: dict | None = None,
    language: str = "zh",
    use_llm: bool = True,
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

    is_en = _language_is_en(language)
    ranked_desc = sorted(DIMENSIONS, key=lambda item: dimension_scores[item[0]], reverse=True)
    ranked_asc = sorted(DIMENSIONS, key=lambda item: dimension_scores[item[0]])
    label_map = report_dimension_names(language)
    if is_en:
        strengths = [
            f"{label_map[key]} is your strongest area ({dimension_scores[key]}/100)."
            for key, _name in ranked_desc[:2]
        ]
    else:
        strengths = [
            f"{name}表现最好（{dimension_scores[key]} 分）" for key, name in ranked_desc[:2]
        ]
    top_keys = {key for key, _name in ranked_desc[:2]}
    weakness_pool = [item for item in ranked_asc if item[0] not in top_keys]
    if is_en:
        weaknesses = [
            f"{label_map[key]} is relatively weak ({dimension_scores[key]}/100)."
            for key, _name in weakness_pool[:2]
        ]
    else:
        weaknesses = [
            f"{name}相对薄弱（{dimension_scores[key]} 分）"
            for key, name in weakness_pool[:2]
        ]
    suggestions = _suggestions(dimension_scores, language)
    if not modules.get("suggestions", True):
        suggestions = []

    extra = {}
    if context:
        extra = {
            "job_match": context.get("job_match"),
            "knowledge_points": context.get("knowledge_points"),
        }
    extra["evidence"] = evidence
    extra["dimension_labels"] = label_map
    extra["language"] = "en" if is_en else "zh"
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
        "language": "en" if is_en else "zh",
        "engine": "fallback",
        "extra": extra,
    }

    if not use_llm:
        # 详情页等读路径需要即时补算时只走规则引擎，避免请求内调用 LLM。
        return result

    if is_en:
        user_prompt = (
            f"Total score: {total_score}\n"
            f"Answered: {answered_count}/{total}\n"
            f"Dimension scores: {dimension_scores}\n"
            f"Rule-based strengths: {strengths}\n"
            f"Rule-based weaknesses: {weaknesses}\n"
            "Per-question evidence (category, follow-up scores, answer excerpts):\n"
            f"{_report_evidence_lines(answered, language)}\n"
            "Write specific, actionable strengths, weaknesses and suggestions in English; "
            "each suggestion must point to a concrete next step and cite the evidence where possible."
        )
        report_system = _REPORT_SYSTEM_EN
    else:
        user_prompt = (
            f"总分：{total_score}\n"
            f"已答题目：{answered_count}/{total}\n"
            f"维度得分：{dimension_scores}\n"
            f"规则引擎给出的优势：{strengths}\n"
            f"规则引擎给出的短板：{weaknesses}\n"
            "逐题证据（含知识点标签、追问得分与缺口、作答摘录）：\n"
            f"{_report_evidence_lines(answered, language)}\n"
            "请结合逐题证据，输出更具体、可执行的优势、短板与建议；"
            "建议必须指向可操作的下一步，并尽量引用题目或追问中的证据。"
        )
        report_system = _REPORT_SYSTEM
    try:
        data = llm.complete_json(
            report_system, user_prompt, _REPORT_SCHEMA, stage="report_summary",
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
