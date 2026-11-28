"""质量基准评测脚本：基于 golden_set.json 产出 5 项质量指标。

用法（在 backend 目录执行）：
    python scripts/eval_quality.py

设计原则：
1. 只复用现有业务能力（出题、参考答案、单题评分、报告六维），不新增业务逻辑；
2. 单组用例失败只标记 covered=false，脚本整体不崩溃；
3. 数据库不可用或依赖缺失时输出降级报告，指标保持 null 而不是 0。
"""

from __future__ import annotations

import json
import logging
import math
import random
import re
import statistics
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

# 保证在 backend 目录直接运行时可以导入 app 包。
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

GOLDEN_PATH = BACKEND_DIR / "eval" / "golden_set.json"
REPORT_PATH = BACKEND_DIR / "eval" / "last_report.json"

# 每组用例的题量与评分重复次数。
QUESTIONS_PER_CASE = 8
SCORING_REPEATS = 3
# 抽题内部使用随机全序，固定种子保证同一份基准集可复现。
RANDOM_SEED = 20261127

# 六维评分口径与 interviewer.DIMENSIONS 保持一致，仅在此处固定键名用于统计。
DIMENSION_KEYS = (
    "professional",
    "logic",
    "expression",
    "job_match",
    "adaptability",
    "professionalism",
)

TARGETS = {
    "position_relevance": 70,
    "duplicate_rate": 5,
    "reference_hit_rate": 80,
    "score_consistency_stddev": 3,
    "latency_p95_ms": 8000,
}

# 行业术语补充表：与用例 expected_skills 合并后作为「参考答案行业命中率」的判定词表。
DOMAIN_TERMS = {
    "it": ["QPS", "P99", "缓存", "数据库", "接口", "部署", "灰度", "监控"],
    "semiconductor": ["晶圆", "光刻", "刻蚀", "薄膜", "SPC", "PDK", "缺陷", "产能"],
    "maritime": ["船级社", "压载", "主机", "轴系", "螺旋桨", "焊接", "管系", "试航"],
    "law": ["诉讼", "仲裁", "条款", "证据", "违约", "赔偿", "法条", "合规"],
    "retail": ["GMV", "UV", "客单价", "转化率", "库存周转", "陈列", "促销", "毛利"],
    "new_energy": ["SOC", "SOH", "PCS", "光伏", "峰谷", "并网", "热管理", "充放电"],
    "education": ["学情", "知识点", "教案", "课堂", "错题", "分层", "测评", "续报"],
    "gaming": ["付费率", "伤害公式", "成长曲线", "抽卡", "版本", "战斗", "埋点", "流失"],
    "logistics": ["VRP", "TMS", "时效", "履约", "分拣", "拣货", "库存周转", "差错率"],
    "textile": ["面料", "版型", "打样", "大货", "色卡", "排产", "缝制", "准交率"],
    "hospitality": ["入住率", "平均房价", "ADR", "OCC", "客房", "客诉", "渠道", "超订"],
    "consulting": ["MECE", "框架", "路线图", "尽调", "商业模式", "降本", "组织", "估值"],
}

# 正常出题不会出现重复题干；此处用于归一化后判重。
_PUNCT_RE = re.compile(r"[\s，。？！、；：「」『』“”\"'（）()\[\]{}<>《》\-—_/\\|·,.:;!?]")


def _import_services():
    """延迟导入业务服务：依赖或数据库异常时由调用方降级处理。"""
    from app.services import coach, interviewer  # noqa: F401
    from app.services.question_bank import pick_questions  # noqa: F401

    return coach, interviewer, pick_questions


def _load_cases() -> list[dict]:
    data = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        data = data.get("cases") or []
    return [item for item in data if isinstance(item, dict)]


def _dedupe(items):
    seen = set()
    result = []
    for item in items:
        text = str(item or "").strip()
        if text and text not in seen:
            seen.add(text)
            result.append(text)
    return result


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 2) if values else None


def _p95(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, math.ceil(0.95 * len(ordered)) - 1)
    return round(ordered[index], 1)


def _normalize_text(text: str) -> str:
    return _PUNCT_RE.sub("", text or "")


def _position_relevance(questions: list[dict], expected: list[str]) -> float:
    """题目技能标签覆盖 expected_skills 的比例（百分比）。"""
    if not expected:
        return 0.0
    tags = _dedupe(
        tag for question in questions for tag in (question.get("skill_tags") or [])
    )
    tag_set = {tag.casefold() for tag in tags}
    matched = [term for term in expected if term.casefold() in tag_set]
    return round(100.0 * len(matched) / len(expected), 2)


def _duplicate_rate(questions: list[dict]) -> float:
    """同组内题干（归一化后）重复数占题目总数的比例（百分比）。"""
    if not questions:
        return 0.0
    normalized = [_normalize_text(question.get("text") or "") for question in questions]
    normalized = [text for text in normalized if text]
    duplicated = len(normalized) - len(set(normalized))
    return round(100.0 * duplicated / len(questions), 2)


def _reference_text(question: dict, domain: str, coach) -> str:
    """拼接 coach.build_reference 的参考要点与 STAR 模板文本。"""
    reference = coach.build_reference(question, domain)
    parts = [str(item) for item in (reference.get("points") or [])]
    star = reference.get("star") or {}
    parts.extend(str(value) for value in star.values() if value)
    return "\n".join(parts)


def _reference_hit_rate(
    questions: list[dict], terms: list[str], domain: str, coach
) -> float:
    """参考答案文本命中行业术语的比例（百分比）。"""
    if not questions or not terms:
        return 0.0
    text = "\n".join(_reference_text(question, domain, coach) for question in questions)
    text_folded = text.casefold()
    matched = [term for term in terms if term.casefold() in text_folded]
    return round(100.0 * len(matched) / len(terms), 2)


def _score_round(questions: list[dict], answers: list[str], interviewer) -> dict:
    """复用 interviewer.evaluate_answer 评分，再用 build_report 汇总六维。"""
    scored = []
    for index, question in enumerate(questions):
        item = dict(question)
        if index < len(answers):
            item["answer_score"] = int(
                interviewer.evaluate_answer(item, answers[index]).get("score") or 0
            )
        else:
            item["answer_score"] = None
        scored.append(item)
    report = interviewer.build_report(
        {"id": None, "question_total": len(questions)}, scored
    )
    return report.get("dimension_scores") or {}


def _score_consistency(rounds: list[dict]) -> float:
    """同一份作答重复评分的六维分数平均标准差。"""
    if len(rounds) < 2:
        return 0.0
    deviations = []
    for key in DIMENSION_KEYS:
        values = [float(round_scores.get(key) or 0) for round_scores in rounds]
        deviations.append(statistics.pstdev(values))
    return round(sum(deviations) / len(deviations), 2)


def _metric_note(
    relevance: float, duplicate: float, hit: float, stddev: float, elapsed: float
) -> str:
    return (
        f"题量 {QUESTIONS_PER_CASE}；相关性 {relevance}%；重复率 {duplicate}%；"
        f"参考命中 {hit}%；一致性 {stddev}；耗时 {elapsed:.0f}ms"
    )


def _evaluate_case(case: dict, services) -> dict:
    """评估单组用例：任何异常只标记未覆盖，不影响其他用例。"""
    coach, interviewer, pick_questions = services
    case_id = str(case.get("id") or "unknown")
    domain = str(case.get("domain") or "it")
    expected = _dedupe(case.get("expected_skills") or [])
    # 作答按顺序与题目一一对应，不能去重，否则会错位。
    answers = [
        str(item).strip()
        for item in (case.get("sample_answers") or [])
        if str(item).strip()
    ]

    if not expected or not answers:
        return {
            "id": case_id,
            "covered": False,
            "notes": "用例缺少 expected_skills 或 sample_answers，无法评估",
        }

    try:
        started = time.perf_counter()
        # expected_skills 是人工标注的目标技能，这里显式传入，测“抽题覆盖能力”；
        # 线上仍由简历 + JD 的 match_skills 识别，不依赖基准集。
        questions = pick_questions(
            {"skills": []},
            case.get("jd_text") or "",
            QUESTIONS_PER_CASE,
            domain=domain,
            target_skills=expected,
        )
        generated_ms = (time.perf_counter() - started) * 1000
        if not questions:
            return {
                "id": case_id,
                "covered": False,
                "notes": "题库不可用或该行业暂无题目，出题返回 0 题",
            }

        terms = _dedupe(expected + DOMAIN_TERMS.get(domain, []))
        relevance = _position_relevance(questions, expected)
        duplicate = _duplicate_rate(questions)
        hit = _reference_hit_rate(questions, terms, domain, coach)

        rounds = []
        score_started = time.perf_counter()
        rounds.append(_score_round(questions, answers, interviewer))
        score_ms = (time.perf_counter() - score_started) * 1000
        for _ in range(SCORING_REPEATS - 1):
            rounds.append(_score_round(questions, answers, interviewer))
        stddev = _score_consistency(rounds)

        elapsed_ms = round(generated_ms + score_ms, 1)
        note = _metric_note(relevance, duplicate, hit, stddev, elapsed_ms)
        if len(questions) < QUESTIONS_PER_CASE:
            note += f"；题量不足（{len(questions)} 题）"
        return {
            "id": case_id,
            "covered": True,
            "notes": note,
            "raw": {
                "position_relevance": relevance,
                "duplicate_rate": duplicate,
                "reference_hit_rate": hit,
                "score_consistency_stddev": stddev,
                "latency_p95_ms": elapsed_ms,
            },
        }
    except Exception as exc:  # 单组失败不影响整体
        return {
            "id": case_id,
            "covered": False,
            "notes": f"评估异常：{exc.__class__.__name__}: {exc}",
        }


def _build_report(cases: list[dict], results: list[dict]) -> dict:
    covered = [item for item in results if item.get("covered")]
    metrics = {
        "position_relevance": _mean(
            [item["raw"]["position_relevance"] for item in covered]
        ),
        "duplicate_rate": _mean([item["raw"]["duplicate_rate"] for item in covered]),
        "reference_hit_rate": _mean(
            [item["raw"]["reference_hit_rate"] for item in covered]
        ),
        "score_consistency_stddev": _mean(
            [item["raw"]["score_consistency_stddev"] for item in covered]
        ),
        "latency_p95_ms": _p95([item["raw"]["latency_p95_ms"] for item in covered]),
    }
    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "cases_total": len(cases),
        "cases_covered": len(covered),
        "metrics": metrics,
        "targets": dict(TARGETS),
        "cases": [
            {
                "id": item["id"],
                "covered": bool(item.get("covered")),
                "notes": item.get("notes") or "",
            }
            for item in results
        ],
    }


def _metric_passes(key: str, value: float | None, target: float) -> bool:
    if value is None:
        return False
    if key in {"duplicate_rate", "score_consistency_stddev", "latency_p95_ms"}:
        return value <= target
    return value >= target


def main() -> int:
    # 评测过程会触发大量「无 LLM Key 走规则引擎」告警，这里只保留错误级别，
    # 避免淹没脚本自身的指标输出。
    logging.getLogger("app.llm").setLevel(logging.ERROR)
    random.seed(RANDOM_SEED)

    try:
        cases = _load_cases()
    except Exception as exc:
        print(f"[eval_quality] 读取基准集失败：{exc}")
        return 1

    try:
        services = _import_services()
    except Exception as exc:
        # 依赖或数据库模块缺失：输出降级报告，全部用例标记未覆盖。
        print(f"[eval_quality] 服务模块不可用，输出降级报告：{exc}")
        traceback.print_exc()
        results = [
            {
                "id": str(case.get("id") or "unknown"),
                "covered": False,
                "notes": f"服务模块不可用：{exc.__class__.__name__}",
            }
            for case in cases
        ]
    else:
        results = [_evaluate_case(case, services) for case in cases]

    report = _build_report(cases, results)
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print(
        f"[eval_quality] 用例 {report['cases_total']} 组，覆盖 {report['cases_covered']} 组，"
        f"报告已写入 {REPORT_PATH}"
    )
    for key, value in report["metrics"].items():
        target = report["targets"].get(key)
        if value is None:
            print(f"  - {key}: 不可用（目标 {target}）")
        else:
            print(f"  - {key}: {value}（目标 {target}）")
    for item in report["cases"]:
        if not item["covered"]:
            print(f"  ! {item['id']} 未覆盖：{item['notes']}")

    failed = [
        key for key, value in report["metrics"].items()
        if not _metric_passes(key, value, float(report["targets"][key]))
    ]
    if failed:
        print(f"[eval_quality] 质量门禁未通过：{', '.join(failed)}")
        return 1
    print("[eval_quality] 质量门禁通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
