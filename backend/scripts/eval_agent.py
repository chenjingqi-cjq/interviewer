"""AI 智能体评测脚本：40 组岗位样本，输出 9 项指标与脚本报告。

用法（在 backend 目录执行）：
    python scripts/eval_agent.py              # 默认规则基线（DEMO_MODE=1）
    python scripts/eval_agent.py --llm        # 演示对比：真实模型通道
    python scripts/eval_agent.py --compare    # 同时跑基线 + 模型通道并生成对比

指标口径：
1. 出题相关性：题目技能标签/题干命中岗位关键词的比例；
2. 追问命中：触发的追问文本是否指向题目技能词（并给出触发率）；
3. 评分一致性：同一份作答重复评分的分数标准差（越小越稳）；
4. 降级率：出题与评分调用中未走 LLM、回退规则引擎的比例；
5. P95 延迟：单题评分耗时的 95 分位；
6. 轨迹完整率：规划覆盖、追问缺口、报告证据、错误模式四项能力齐全的比例；
7. 追问有效率：触发追问中同时具备缺口分类与技术词指向的比例；
8. 记忆命中率：把上一场薄弱点作为聚焦重新出题时，命中聚焦题的比例；
9. 建议可执行率：报告建议中包含动作动词或量化目标的比例。

脚本只复用现有服务能力，不写数据库、不改业务逻辑；任一用例异常只标记未覆盖。
报告写入 backend/eval/agent_report.json；--llm 写 agent_report_llm.json；
--compare 额外写 agent_report_compare.json。
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import os
import re
import statistics
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

EVAL_DIR = BACKEND_DIR / "eval"
REPORT_BASE = EVAL_DIR / "agent_report.json"
REPORT_LLM = EVAL_DIR / "agent_report_llm.json"
REPORT_LOCAL_FT = EVAL_DIR / "agent_report_local_ft.json"
REPORT_COMPARE = EVAL_DIR / "agent_report_compare.json"
QUESTIONS_PER_CASE = 5
SCORING_REPEATS = 2
TARGETS = {
    "question_relevance": 60,
    "followup_hit_rate": 80,
    "followup_effectiveness": 80,
    "score_consistency_stddev": 6,
    "score_gap": 10,
    "strong_above_weak_rate": 80,
    "latency_p95_ms": 8000,
    "trace_completeness": 80,
    "memory_hit_rate": 60,
    "suggestion_actionability": 80,
}
_ACTION_RE = re.compile(
    r"(补强|训练|优化|复盘|练习|准备|整理|复述|拆解|对比|记录|补充|使用|先|再|最后|\d)"
)
_MODEL_ENGINES = {"llm", "local-ft", "local_ft"}


def _is_model_engine(engine: str | None) -> bool:
    return (engine or "").lower() in _MODEL_ENGINES

# 40 组岗位样本：覆盖题库已支持的两个方向（IT / 水生医学）。
# 关键词用于判相关性，不作为线上出题输入。
CASES = [
    {"id": "backend", "job": "后端开发工程师", "jd": "负责高并发接口与微服务架构", "keywords": ["MySQL", "Redis", "分布式", "高并发", "微服务"]},
    {"id": "frontend", "job": "前端开发工程师", "jd": "负责页面性能与 HTTP 接口联调", "keywords": ["HTTP", "HTTPS", "性能", "团队协作", "沟通能力"]},
    {"id": "qa", "job": "测试工程师", "jd": "负责接口测试、缺陷管理与监控", "keywords": ["MySQL", "Redis", "分布式", "监控", "解决问题"]},
    {"id": "algorithm", "job": "算法工程师", "jd": "负责模型服务性能与分布式训练", "keywords": ["SQL", "分布式", "性能", "学习能力", "微服务"]},
    {"id": "data_analyst", "job": "数据分析师", "jd": "负责指标体系、SQL 查询与监控", "keywords": ["SQL", "MySQL", "监控", "性能", "学习能力"]},
    {"id": "devops", "job": "运维工程师", "jd": "负责容器化部署与线上监控", "keywords": ["Docker", "Kubernetes", "监控", "高并发", "分布式"]},
    {"id": "security", "job": "安全工程师", "jd": "负责接口鉴权与传输安全", "keywords": ["JWT", "OAuth", "HTTPS", "TCP/IP", "HTTP"]},
    {"id": "messaging", "job": "中间件工程师", "jd": "负责消息队列与分布式事务", "keywords": ["Kafka", "RabbitMQ", "RocketMQ", "消息队列", "分布式"]},
    {"id": "project", "job": "项目经理", "jd": "负责项目计划、跨部门协作与交付", "keywords": ["项目管理", "跨部门协作", "沟通协调", "团队协作", "领导力"]},
    {"id": "architect", "job": "架构师", "jd": "负责微服务拆分与高并发架构设计", "keywords": ["微服务", "分布式", "高并发", "Redis", "性能"]},
    {"id": "java", "job": "Java 开发工程师", "jd": "负责 Spring 服务开发与数据库优化", "keywords": ["Java", "Spring", "MySQL", "索引", "高并发"]},
    {"id": "python", "job": "Python 开发工程师", "jd": "负责数据接口与缓存策略", "keywords": ["Redis", "接口", "MySQL", "性能", "分布式"]},
    {"id": "go", "job": "Go 开发工程师", "jd": "负责高并发服务与消息队列", "keywords": ["高并发", "Kafka", "分布式", "微服务", "性能"]},
    {"id": "mobile", "job": "移动端开发工程师", "jd": "负责 App 接口联调与性能优化", "keywords": ["HTTP", "性能", "接口", "团队协作", "沟通能力"]},
    {"id": "dba", "job": "数据库管理员", "jd": "负责 MySQL 索引优化与故障排查", "keywords": ["MySQL", "索引", "SQL", "监控", "解决问题"]},
    {"id": "sre", "job": "SRE 工程师", "jd": "负责稳定性、监控告警与容量规划", "keywords": ["监控", "分布式", "高并发", "Docker", "解决问题"]},
    {"id": "bigdata", "job": "大数据开发工程师", "jd": "负责数据链路与分布式计算", "keywords": ["分布式", "Kafka", "SQL", "性能", "高并发"]},
    {"id": "aiops", "job": "智能运维工程师", "jd": "负责日志监控与自动化排障", "keywords": ["监控", "日志", "分布式", "Docker", "解决问题"]},
    {"id": "product", "job": "产品经理", "jd": "负责需求拆解、跨团队协作与数据验证", "keywords": ["项目管理", "沟通协调", "团队协作", "数据分析", "解决问题"]},
    {"id": "tech_lead", "job": "技术负责人", "jd": "负责架构决策、团队协作与交付质量", "keywords": ["架构", "微服务", "团队协作", "领导力", "项目管理"]},
    {"id": "aqua_farm", "job": "水产养殖技术员", "jd": "负责池塘养殖管理与水质调控", "keywords": ["养殖管理", "水质调控", "育苗", "饲料配方", "循环水养殖"]},
    {"id": "aqua_vet", "job": "水生兽医", "jd": "负责鱼病诊断、疫苗与兽药使用", "keywords": ["鱼病学", "病原微生物", "病理切片", "疫苗", "兽药"]},
    {"id": "aqua_water", "job": "水质检测员", "jd": "负责水质检测与生物安全管理", "keywords": ["水质检测", "水质", "亚硝酸盐", "生物安全", "疫病防控"]},
    {"id": "aqua_disease", "job": "病害防治员", "jd": "负责疫病防控、药敏试验与细菌分离", "keywords": ["疫病防控", "药敏试验", "细菌分离", "病原检测", "渔药"]},
    {"id": "aqua_seed", "job": "育苗工程师", "jd": "负责苗种繁育与循环水养殖", "keywords": ["育苗", "水质调控", "养殖管理", "饲料配方", "循环水养殖"]},
    {"id": "aqua_quarantine", "job": "水生动物检疫员", "jd": "负责水生动物检疫与 PCR 检测", "keywords": ["水生动物检疫", "生物安全", "PCR", "病原检测", "疫病防控"]},
    {"id": "aqua_feed", "job": "水产饲料研发", "jd": "负责饲料配方与养殖效果统计", "keywords": ["饲料配方", "生物统计", "养殖管理", "水质调控", "学习能力"]},
    {"id": "aqua_lab", "job": "水产实验室检测员", "jd": "负责 PCR、细胞培养与药敏试验", "keywords": ["PCR", "细胞培养", "细菌分离", "药敏试验", "病理切片"]},
    {"id": "aqua_fishery", "job": "渔业管理员", "jd": "负责养殖管理与生物安全巡查", "keywords": ["养殖管理", "疫病防控", "生物安全", "团队协作", "沟通协调"]},
    {"id": "aqua_process", "job": "水产加工质检员", "jd": "负责加工环节水质检测与渔药残留", "keywords": ["水质检测", "生物安全", "渔药", "团队协作", "解决问题"]},
    {"id": "aqua_pharmacy", "job": "渔药技术员", "jd": "负责渔药使用指导与休药期管理", "keywords": ["渔药", "兽药", "休药期", "药敏试验", "疫病防控"]},
    {"id": "aqua_breed", "job": "水产育种工程师", "jd": "负责苗种选育与养殖数据统计", "keywords": ["育苗", "苗种", "养殖管理", "生物统计", "水质调控"]},
    {"id": "aqua_ecology", "job": "水域生态监测员", "jd": "负责水质监测与藻类水华预警", "keywords": ["水质检测", "藻类", "水华", "生物安全", "疫病防控"]},
    {"id": "aqua_immunity", "job": "水生免疫研究员", "jd": "负责疫苗研发与免疫效果评估", "keywords": ["疫苗", "免疫", "抗体", "病原微生物", "细胞培养"]},
    {"id": "aqua_pathology", "job": "水生病理检验员", "jd": "负责病理切片与病原分离鉴定", "keywords": ["病理切片", "病原检测", "细菌分离", "PCR", "药敏试验"]},
    {"id": "aqua_hatchery", "job": "孵化场技术员", "jd": "负责孵化管理、水质调控与病害防控", "keywords": ["育苗", "水质调控", "疫病防控", "养殖管理", "循环水养殖"]},
    {"id": "aqua_consult", "job": "水产技术顾问", "jd": "负责养殖方案咨询与现场问题处理", "keywords": ["养殖管理", "水质调控", "疫病防控", "沟通协调", "解决问题"]},
    {"id": "aqua_sales", "job": "水产投入品销售", "jd": "负责饲料与渔药产品技术支持", "keywords": ["饲料配方", "渔药", "沟通协调", "团队协作", "学习能力"]},
    {"id": "aqua_quality", "job": "水产品质检员", "jd": "负责药残检测与质量体系管理", "keywords": ["渔药", "休药期", "水质检测", "生物安全", "药敏试验"]},
    {"id": "aqua_research", "job": "水产科研助理", "jd": "负责实验设计、数据统计与论文整理", "keywords": ["生物统计", "PCR", "细胞培养", "学习能力", "病原检测"]},
    # 非技术岗位与管理类补充：覆盖 52 组，避免评测只偏 IT / 水生医学。
    {"id": "hr", "job": "人力资源专员", "jd": "负责招聘、绩效与员工关系", "keywords": ["招聘", "绩效", "员工关系", "沟通协调", "团队协作"]},
    {"id": "finance", "job": "财务分析师", "jd": "负责预算、报表与成本分析", "keywords": ["财务分析", "预算", "报表", "成本", "数据分析"]},
    {"id": "marketing", "job": "市场专员", "jd": "负责品牌推广、活动策划与数据复盘", "keywords": ["市场推广", "活动策划", "品牌", "数据分析", "沟通协调"]},
    {"id": "sales", "job": "销售经理", "jd": "负责客户开发、商务谈判与业绩达成", "keywords": ["客户开发", "商务谈判", "业绩", "沟通协调", "团队协作"]},
    {"id": "operations", "job": "运营专员", "jd": "负责用户增长、活动运营与转化分析", "keywords": ["用户增长", "活动运营", "数据分析", "转化率", "沟通协调"]},
    {"id": "supply_chain", "job": "供应链专员", "jd": "负责采购、库存与供应商管理", "keywords": ["采购", "库存", "供应商管理", "物流", "成本"]},
    {"id": "manufacturing", "job": "生产主管", "jd": "负责生产计划、质量管理与班组协作", "keywords": ["生产计划", "质量管理", "精益", "团队协作", "解决问题"]},
    {"id": "education", "job": "课程顾问", "jd": "负责课程咨询、续报与客户服务", "keywords": ["课程咨询", "销售", "沟通协调", "续报", "客户服务"]},
    {"id": "healthcare", "job": "医药代表", "jd": "负责产品知识传递、客户拜访与合规", "keywords": ["产品知识", "客户拜访", "合规", "沟通协调", "销售"]},
    {"id": "customer_service", "job": "客服主管", "jd": "负责客诉处理、服务流程与团队管理", "keywords": ["客诉", "服务流程", "团队管理", "沟通协调", "解决问题"]},
    {"id": "design", "job": "UI 设计师", "jd": "负责交互设计、视觉规范与用户研究", "keywords": ["交互设计", "视觉规范", "用户研究", "团队协作", "沟通能力"]},
    {"id": "legal", "job": "法务专员", "jd": "负责合同审查、合规与法律检索", "keywords": ["合同审查", "合规", "法律检索", "沟通协调", "风险管理"]},
]

_PUNCT = " \t\r\n，。？！、；：“”‘’（）()【】[]<>《》-—_/\\|·,.:;!?"


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 2) if values else None


def _p95(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)], 1)


def _percent(numerator: float, denominator: float) -> float:
    return round(100.0 * numerator / denominator, 2) if denominator else 0.0


def _dedupe(items) -> list[str]:
    seen, result = set(), []
    for item in items:
        text = str(item or "").strip()
        if text and text not in seen:
            seen.add(text)
            result.append(text)
    return result


def _term_in(term: str, text: str) -> bool:
    return term.casefold() in (text or "").casefold()


def _question_relevance(questions: list[dict], keywords: list[str]) -> float:
    """每题命中任一岗位关键词即算相关。"""
    if not questions or not keywords:
        return 0.0
    relevant = 0
    for question in questions:
        text = " ".join(
            [
                str(question.get("text") or ""),
                str(question.get("category") or ""),
                " ".join(str(tag) for tag in (question.get("skill_tags") or [])),
            ]
        )
        if any(_term_in(term, text) for term in keywords):
            relevant += 1
    return round(100.0 * relevant / len(questions), 2)


def _weak_answer(question: dict) -> str:
    tags = [str(tag) for tag in (question.get("skill_tags") or [])]
    term = tags[0] if tags else str(question.get("category") or "这个领域")
    domain_term = "水质" if (question.get("domain") or "it") == "aquatic" else "接口"
    return (
        f"我对{term}有一些了解，平时也会接触{domain_term}相关的工作，"
        "主要按需求完成任务，遇到问题会及时和同事沟通处理，"
        "但还没有系统总结过具体的做法、取舍和最终效果。"
    )


def _strong_answer(question: dict) -> str:
    tags = [str(tag) for tag in (question.get("skill_tags") or [])]
    term = tags[0] if tags else str(question.get("category") or "这个问题")
    return (
        f"首先我会围绕{term}拆解目标和约束，其次对比两种方案的收益与风险，"
        "最后用数据验收：把平均耗时从 300 毫秒降到 90 毫秒，覆盖率提升到 95%，"
        "并补充监控告警，确保上线后可以持续观测。"
    )


def _followup_hit(
    follow_up: dict | None, question: dict, answer: str, interviewer
) -> tuple[bool, bool]:
    """返回 (是否触发, 追问是否引用了作答中的技术词)。"""
    if not follow_up:
        return False, False
    text = str(follow_up.get("text") or "")
    terms = interviewer._extract_tech_terms(question, answer)
    return True, any(term and term in text for term in terms)


def _report_actionability(suggestions: list[str]) -> float:
    if not suggestions:
        return 0.0
    usable = sum(
        1
        for item in suggestions
        if len(str(item or "").strip()) >= 8 and _ACTION_RE.search(str(item))
    )
    return _percent(usable, len(suggestions))


def _trace_completeness(
    questions: list[dict], plan_categories: list[str], report: dict, interviewer
) -> float:
    """四项智能体能力齐全度：规划覆盖、追问缺口、报告证据、错误模式。"""
    targets: dict[str, int] = {}
    for category in plan_categories:
        dimension = interviewer.CATEGORY_TO_DIMENSION.get(category)
        if dimension:
            targets[dimension] = targets.get(dimension, 0) + 1
    actual: dict[str, int] = {}
    for question in questions:
        dimension = interviewer.question_dimension(question)
        actual[dimension] = actual.get(dimension, 0) + 1
    plan_covered = all(actual.get(key, 0) >= need for key, need in targets.items())

    follow_ups = [
        item
        for question in questions
        for item in (question.get("follow_up"), question.get("follow_up2"))
        if item
    ]
    gap_ready = bool(follow_ups) and all(
        (item.get("gap") in interviewer.GAP_LABELS) for item in follow_ups
    )

    evidence = (report.get("extra") or {}).get("evidence") or {}
    report_ready = bool(
        report.get("strengths")
        and report.get("weaknesses")
        and report.get("suggestions")
        and any(int(value or 0) > 0 for value in evidence.values())
    )

    pattern_ready = bool(follow_ups) and any(item.get("gap") for item in follow_ups)

    checks = [plan_covered, gap_ready, report_ready, pattern_ready]
    return _percent(sum(1 for item in checks if item), len(checks))


def _evaluate_case(case: dict, services) -> dict:
    interviewer, detect_domain, question_bank = services
    domain = detect_domain(case["job"], case["jd"])
    questions, engine = interviewer.generate_questions(
        {"skills": list(case["keywords"])},
        case["jd"],
        QUESTIONS_PER_CASE,
        domain=domain,
        mode="standard",
        difficulty="adaptive",
    )
    if not questions:
        return {"id": case["id"], "covered": False, "notes": "出题返回 0 题"}

    fallback_calls = 0 if _is_model_engine(engine) else 1
    latencies, consistency = [], []
    strong_scores, weak_scores = [], []
    triggered = expected_followups = hits = effective = 0

    for question in questions:
        scores = []
        for _ in range(SCORING_REPEATS):
            started = time.perf_counter()
            result = interviewer.evaluate_answer(question, _weak_answer(question), "standard")
            latencies.append((time.perf_counter() - started) * 1000)
            if not _is_model_engine(result.get("engine")):
                fallback_calls += 1
            scores.append(float(result.get("score") or 0))
        consistency.append(statistics.pstdev(scores) if len(scores) > 1 else 0.0)
        question["answer_score"] = int(round(scores[-1]))
        question["answer_text"] = _weak_answer(question)
        weak_result = interviewer.evaluate_answer(question, question["answer_text"], "standard")
        if not _is_model_engine(weak_result.get("engine")):
            fallback_calls += 1
        follow_up = weak_result.get("follow_up")
        question["follow_up"] = follow_up
        fired, hit = _followup_hit(follow_up, question, question["answer_text"], interviewer)
        if fired:
            triggered += 1
            if hit and (follow_up or {}).get("gap") in interviewer.GAP_LABELS:
                effective += 1
        if scores[-1] < 70:
            expected_followups += 1
            if fired and hit:
                hits += 1

        strong = interviewer.evaluate_answer(question, _strong_answer(question), "standard")
        if not _is_model_engine(strong.get("engine")):
            fallback_calls += 1
        strong_scores.append(float(strong.get("score") or 0))
        weak_scores.append(float(scores[-1]))

    plan_categories = question_bank.plan_for(len(questions))
    report = interviewer.build_report(
        {"id": 0, "question_total": len(questions), "jd_text": case["jd"]}, questions
    )
    actionability = _report_actionability(report.get("suggestions") or [])
    trace_score = _trace_completeness(questions, plan_categories, report, interviewer)

    # 记忆命中：把本场出现最多的技能标签当作上一场薄弱点，重新出题验证聚焦题。
    tag_counts: dict[str, int] = {}
    for question in questions:
        for tag in question.get("skill_tags") or []:
            tag_counts[str(tag)] = tag_counts.get(str(tag), 0) + 1
    focus_tag = max(tag_counts, key=tag_counts.get) if tag_counts else ""
    memory_hit = 0.0
    if focus_tag:
        focused_questions, _focused_engine = interviewer.generate_questions(
            {"skills": [focus_tag]},
            case["jd"],
            QUESTIONS_PER_CASE,
            domain=domain,
            mode="standard",
            difficulty="adaptive",
            focus_knowledge=focus_tag,
        )
        memory_hit = _percent(
            sum(1 for item in focused_questions if item.get("focus")),
            len(focused_questions),
        )

    total_calls = 1 + len(questions) * (SCORING_REPEATS + 2)
    return {
        "id": case["id"],
        "covered": True,
        "raw": {
            "question_relevance": _question_relevance(questions, case["keywords"]),
            "followup_hit_rate": _percent(hits, expected_followups),
            "followup_effectiveness": _percent(effective, triggered),
            "followup_trigger_rate": _percent(triggered, len(questions)),
            "score_consistency_stddev": round(
                sum(consistency) / len(consistency), 2
            ) if consistency else 0.0,
            # 区分度：强答案与弱答案的平均分差，以及强答案得分更高的比例。
            "score_gap": round(
                _mean(strong_scores) - _mean(weak_scores), 2
            ) if strong_scores and weak_scores else 0.0,
            "strong_above_weak_rate": _percent(
                sum(1 for s, w in zip(strong_scores, weak_scores) if s > w),
                len(strong_scores),
            ),
            "fallback_rate": _percent(fallback_calls, total_calls),
            "latency_p95_ms": round(_p95(latencies) or 0.0, 1),
            "trace_completeness": trace_score,
            "memory_hit_rate": memory_hit,
            "suggestion_actionability": actionability,
        },
    }


def _import_services():
    from app.services import interviewer, question_bank
    from app.services.job_domain import detect_domain

    return interviewer, detect_domain, question_bank


def _build_report(results: list[dict], mode: str, llm_available: bool) -> dict:
    covered = [item for item in results if item.get("covered")]
    keys = (
        "question_relevance",
        "followup_hit_rate",
        "followup_effectiveness",
        "score_consistency_stddev",
        "score_gap",
        "strong_above_weak_rate",
        "fallback_rate",
        "trace_completeness",
        "memory_hit_rate",
        "suggestion_actionability",
    )
    metrics = {key: _mean([item["raw"][key] for item in covered]) for key in keys}
    metrics["latency_p95_ms"] = _p95(
        [item["raw"]["latency_p95_ms"] for item in covered]
    )
    trigger_rate = _mean([item["raw"]["followup_trigger_rate"] for item in covered])
    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "mode": mode,
        "llm_available": llm_available,
        "cases_total": len(results),
        "cases_covered": len(covered),
        "metrics": metrics,
        "followup_trigger_rate": trigger_rate,
        "targets": dict(TARGETS),
        "cases": results,
    }


def _run_suite(services, mode: str) -> dict:
    from app.services import llm as llm_service

    results = []
    for case in CASES:
        try:
            results.append(_evaluate_case(case, services))
        except Exception as exc:
            results.append(
                {
                    "id": case["id"],
                    "covered": False,
                    "notes": f"{exc.__class__.__name__}: {exc}",
                }
            )
    return _build_report(results, mode, llm_service.is_enabled())


def _write(path: Path, report: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


def _print_report(report: dict) -> None:
    print(
        f"[eval_agent] 模式 {report['mode']}，样本 {report['cases_total']} 组，"
        f"覆盖 {report['cases_covered']} 组"
    )
    for key, value in report["metrics"].items():
        target = report["targets"].get(key)
        flag = ""
        if value is not None and target is not None:
            if key in {"score_consistency_stddev", "latency_p95_ms"}:
                flag = " 通过" if value <= target else " 未达标"
            else:
                flag = " 通过" if value >= target else " 未达标"
            if key == "fallback_rate":
                flag = "（演示环境为 100% 属预期）"
        print(f"  - {key}: {value}{flag}")
    print(f"  - 追问触发率: {report['followup_trigger_rate']}")
    for item in report["cases"]:
        if not item.get("covered"):
            print(f"  ! {item['id']} 未覆盖：{item.get('notes')}")


def _metric_deltas(base: dict, other: dict) -> dict:
    deltas = {}
    for key in sorted(set(base) | set(other)):
        base_value = base.get(key)
        other_value = other.get(key)
        if isinstance(base_value, (int, float)) and isinstance(other_value, (int, float)):
            deltas[key] = round(other_value - base_value, 2)
    return deltas


def _compare(base: dict, llm: dict) -> dict:
    deltas = _metric_deltas(base["metrics"], llm["metrics"])
    lower_better = {"score_consistency_stddev", "latency_p95_ms", "fallback_rate"}
    wins = sum(
        1
        for key, delta in deltas.items()
        if (delta < 0 if key in lower_better else delta > 0)
    )
    losses = sum(
        1
        for key, delta in deltas.items()
        if (delta > 0 if key in lower_better else delta < 0)
    )
    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "llm_available": llm.get("llm_available"),
        "baseline": base["metrics"],
        "llm": llm["metrics"],
        "deltas": deltas,
        "llm_wins": wins,
        "llm_losses": losses,
        "note": (
            "LLM 通道需要 LLM_API_KEY；未配置时全部回退规则引擎，对比结果等同于基线。"
        ),
    }


def _compare_all(base: dict, teacher: dict, local_ft: dict) -> dict:
    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "engines": {
            "rule": base["metrics"],
            "teacher": teacher["metrics"],
            "local_ft": local_ft["metrics"],
        },
        "deltas": {
            "teacher_vs_rule": _metric_deltas(base["metrics"], teacher["metrics"]),
            "local_ft_vs_rule": _metric_deltas(base["metrics"], local_ft["metrics"]),
            "local_ft_vs_teacher": _metric_deltas(
                teacher["metrics"], local_ft["metrics"]
            ),
        },
        "available": {
            "teacher": teacher.get("llm_available"),
            "local_ft": local_ft.get("llm_available"),
        },
        "note": (
            "teacher 需要 LLM_API_KEY，local-ft 需要本地 OpenAI 兼容服务"
            "（LOCAL_FT_BASE_URL / LOCAL_FT_MODEL）；未就绪的通道会回退规则引擎。"
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="AI 智能体评测")
    parser.add_argument("--llm", action="store_true", help="走教师模型通道（需 LLM_API_KEY）")
    parser.add_argument("--local-ft", action="store_true", help="走本地蒸馏模型通道")
    parser.add_argument("--compare", action="store_true", help="规则基线与教师模型对比")
    parser.add_argument(
        "--compare-all", action="store_true", help="规则 / 教师 / 本地模型三引擎对比"
    )
    args = parser.parse_args()

    logging.getLogger("app.llm").setLevel(logging.ERROR)
    try:
        services = _import_services()
    except Exception as exc:
        print(f"[eval_agent] 服务模块不可用：{exc}")
        traceback.print_exc()
        return 1

    if args.compare_all:
        os.environ["DEMO_MODE"] = "1"
        os.environ.pop("LLM_ENGINE", None)
        base = _run_suite(services, "rule-baseline")
        _write(REPORT_BASE, base)
        os.environ.pop("DEMO_MODE", None)
        os.environ.pop("LLM_ENGINE", None)
        teacher = _run_suite(services, "teacher-channel")
        _write(REPORT_LLM, teacher)
        os.environ["LLM_ENGINE"] = "local-ft"
        local_ft = _run_suite(services, "local-ft-channel")
        _write(REPORT_LOCAL_FT, local_ft)
        compare = _compare_all(base, teacher, local_ft)
        _write(REPORT_COMPARE, compare)
        _print_report(base)
        print("")
        _print_report(teacher)
        print("")
        _print_report(local_ft)
        print(f"\n[eval_agent] 三引擎对比已写入 {REPORT_COMPARE}")
        return 0

    if args.compare:
        os.environ["DEMO_MODE"] = "1"
        os.environ.pop("LLM_ENGINE", None)
        base = _run_suite(services, "rule-baseline")
        _write(REPORT_BASE, base)
        os.environ.pop("DEMO_MODE", None)
        llm = _run_suite(services, "llm-channel")
        _write(REPORT_LLM, llm)
        compare = _compare(base, llm)
        _write(REPORT_COMPARE, compare)
        _print_report(base)
        print("")
        _print_report(llm)
        print(
            f"\n[eval_agent] 对比：LLM 胜 {compare['llm_wins']} 项 / 负 "
            f"{compare['llm_losses']} 项，报告已写入 {REPORT_COMPARE}"
        )
        return 0

    if args.local_ft:
        os.environ.pop("DEMO_MODE", None)
        os.environ["LLM_ENGINE"] = "local-ft"
        report = _run_suite(services, "local-ft-channel")
        _write(REPORT_LOCAL_FT, report)
        _print_report(report)
        print(f"[eval_agent] 报告已写入 {REPORT_LOCAL_FT}")
        return 0

    if args.llm:
        os.environ.pop("DEMO_MODE", None)
        os.environ.pop("LLM_ENGINE", None)
        report = _run_suite(services, "llm-channel")
        _write(REPORT_LLM, report)
        _print_report(report)
        print(f"[eval_agent] 报告已写入 {REPORT_LLM}")
        return 0

    os.environ["DEMO_MODE"] = "1"
    os.environ.pop("LLM_ENGINE", None)
    report = _run_suite(services, "rule-baseline")
    _write(REPORT_BASE, report)
    _print_report(report)
    print(f"[eval_agent] 报告已写入 {REPORT_BASE}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
