"""好/差回答对照验证：同一组 5 道题，比较总分与六维雷达。

默认只走规则引擎（不花外部模型额度）；加 --llm 时同时用真实模型评分。
用法（backend 目录）:
    python scripts/validate_answer_gap.py
    python scripts/validate_answer_gap.py --llm
    python scripts/validate_answer_gap.py --json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services import interviewer  # noqa: E402

QUESTIONS = [
    {
        "text": "作为负责需求调研、PRD撰写和数据分析的产品经理，如果只能依靠一项核心能力持续交付有价值的需求，你会选择哪一项？请结合你过往实际参与的一个需求闭环（比如从用户访谈到上线后数据验证），说明它为什么不可替代。",
        "category": "self_intro", "hint": "结合真实需求闭环说明。", "difficulty": "mid", "domain": "it", "skill_tags": [],
    },
    {
        "text": "你在「校园二手交易平台」项目中负责过某个具体功能的需求分析与PRD输出，请描述当时如何协同开发、测试及UI同学对齐理解，当出现需求理解偏差或排期冲突时，你采取了哪些具体动作确保该功能按预期上线并达成初期目标？",
        "category": "project", "hint": "说明你的具体动作和结果。", "difficulty": "mid", "domain": "it", "skill_tags": [],
    },
    {
        "text": "当你基于用户调研和数据分析输出的PRD被技术负责人质疑可行性（例如认为埋点方案影响性能、或某交互逻辑难以支持AB测试），你会如何组织信息、选择沟通方式，并推动双方就方案达成一致？请用一次真实经历说明。",
        "category": "technical", "hint": "说清你如何验证和取舍。", "difficulty": "mid", "domain": "it", "skill_tags": [],
    },
    {
        "text": "在你主导的一个需要跨职能协作的数据驱动型需求（如优化商品发布转化率）中，产品经理起初仅按需提供文档，未主动参与指标定义或实验设计。你用了什么具体策略，让ta后续主动提出假设、参与漏斗归因，并共同迭代下一轮方案？",
        "category": "collab", "hint": "说清你如何推动协作。", "difficulty": "mid", "domain": "it", "skill_tags": [],
    },
    {
        "text": "作为常需响应紧急需求、高频迭代PRD并同步分析上线效果的产品经理，你如何判断自己当前的工作节奏是否可持续？请分享一个你曾主动调整工作方式（如需求评审机制、数据看板使用习惯或用户反馈收集频次）来保障长期交付质量的真实例子。",
        "category": "motivation", "hint": "给出真实例子和调整后的结果。", "difficulty": "mid", "domain": "it", "skill_tags": [],
    },
]

GOOD = [
    "我最核心的是把用户需求转成可落地产品方案的能力。首先，我会用访谈和问卷找到真实痛点；其次，写成带验收标准的PRD，并和设计、研发对齐；最后看漏斗数据复盘。我曾主导校园二手交易平台从0到1：访谈20位同学后，把发布流程从6步压缩到3步，上线4周发布成功率提升28%，我也因此更确定自己适合产品经理岗位。",
    "我负责的是校园二手交易平台的商品发布功能。首先我访谈了20位同学，发现卖家最头疼的是填写字段太多，于是我把发布流程从6步压缩到3步，并写了清晰的PRD和验收标准。随后我组织设计、研发和测试做需求评审，约定每天同步一次进度。上线4周后，发布成功率提升了28%，我也复盘了流失漏斗，保留了最关键的三个字段。",
    "我会先把争议拆成可验证的问题。当时研发担心埋点影响性能，我先和研发确认性能预算，再把埋点改成异步批量上报；对于AB测试支持的争议，我组织产品和研发一起列出必须采集的指标，做了最小范围的灰度实验。最后我们以实验数据决定方案，既没有影响页面性能，也验证了改动让转化率提升了12%。",
    "我先找产品经理单独聊，了解他为什么只给文档：原来是他不清楚数据需求的价值。之后我邀请他一起定义转化率指标和实验假设，把每周的漏斗归因会固定成15分钟，由他先说判断、我补数据。第二次迭代时他主动提出了两个新假设，我们一起做了AB测试，最终发布转化率提升了9%。",
    "我会看两件事：需求是否经常因为信息不足返工，以及下班后是否还要处理紧急问题。有一段时间我发现每周评审会开两次还是反复改需求，于是我主动把需求评审改成一次带验收清单的会议，并把用户反馈收集从每周改成每天快速整理。调整后返工率下降了25%，紧急需求也能在完整信息下评审，我不需要靠长期加班来维持交付。",
]

BAD = [
    "我沟通能力不错，也很喜欢做产品。平时会用一些软件，愿意学习，应该可以做好产品经理。",
    "我参加过一个项目，大家分工完成了上线。我觉得只要认真负责，多沟通，就一定能做好。",
    "我会听技术负责人的，他们更懂技术，直接按他们说的做就行了。",
    "我会跟他们说要好好配合，毕竟大家都是一个团队的，互相理解一下就好了。",
    "工作节奏还好，忙的时候就加班。我喜欢这个岗位，觉得自己能坚持。",
]


def _score_one(question: dict, answer: str, use_llm: bool) -> tuple[dict, dict]:
    rule = interviewer._score_rule(question, answer)
    if use_llm:
        evaluated = interviewer.evaluate_answer(question, answer, mode="normal", language="zh")
    else:
        evaluated = {"score": rule["score"], "follow_up": None, "engine": "fallback"}
    return rule, evaluated


def _score_set(label: str, answers: list[str], use_llm: bool) -> dict:
    rows = []
    for index, (question, answer) in enumerate(zip(QUESTIONS, answers), start=1):
        rule, evaluated = _score_one(question, answer, use_llm)
        scored = dict(question)
        scored["answer_score"] = evaluated["score"]
        scored["answer_text"] = answer
        rows.append((scored, rule, evaluated))
    profile = {
        "label": label,
        "rows": [
            {
                "idx": index,
                "category": question["category"],
                "rule_score": rule["score"],
                "reported_score": evaluated["score"],
                "engine": evaluated["engine"],
                "follow_up": (evaluated.get("follow_up") or {}).get("text"),
            }
            for index, (question, rule, evaluated) in enumerate(rows, start=1)
        ],
    }
    report = interviewer.build_report(
        {"id": 0, "question_total": len(QUESTIONS)},
        [question for question, _rule, _evaluated in rows],
        use_llm=False,
    )
    profile.update({
        "total_score": report["total_score"],
        "dimension_scores": report["dimension_scores"],
        "hire_verdict": report["hire_verdict"],
    })
    return profile


def run(use_llm: bool = False) -> dict:
    good = _score_set("good", GOOD, use_llm)
    bad = _score_set("bad", BAD, use_llm)
    gaps = {
        key: good["dimension_scores"][key] - bad["dimension_scores"][key]
        for key in good["dimension_scores"]
    }
    checks = {
        "good_total_at_least_70": good["total_score"] >= 70,
        "bad_total_at_most_60": bad["total_score"] <= 60,
        "total_gap_at_least_30": good["total_score"] - bad["total_score"] >= 30,
        "every_dimension_gap_at_least_20": all(value >= 20 for value in gaps.values()),
        "every_good_answer_beats_bad": all(
            good["rows"][index]["reported_score"] > bad["rows"][index]["reported_score"]
            for index in range(len(QUESTIONS))
        ),
        "bad_project_answer_below_60": bad["rows"][1]["reported_score"] < 60,
    }
    return {
        "mode": "llm" if use_llm else "rule-only",
        "samples": len(QUESTIONS),
        "good": good,
        "bad": bad,
        "gaps": {"total": good["total_score"] - bad["total_score"], "dimensions": gaps},
        "checks": checks,
        "passed": all(checks.values()),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="好/差回答评分对照验证")
    parser.add_argument("--llm", action="store_true", help="调用真实模型评分；默认仅规则引擎")
    parser.add_argument("--json", action="store_true", help="输出完整 JSON")
    args = parser.parse_args()
    report = run(use_llm=args.llm)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(
            f"{report['mode']} | 好回答 {report['good']['total_score']} | "
            f"差回答 {report['bad']['total_score']} | 总分差 {report['gaps']['total']}"
        )
        print("六维分差：" + "，".join(f"{key} +{value}" for key, value in report["gaps"]["dimensions"].items()))
        print("通过" if report["passed"] else "未通过")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
