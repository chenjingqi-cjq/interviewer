"""评分校准脚本：用固定小样本对照规则引擎与标注区间。

用法（在 backend 目录）：
    python scripts/calibrate_scoring.py
    python scripts/calibrate_scoring.py --json

输出每条样本的规则分、标注区间、偏差，以及整体 MAE、重复评分波动与
排序相关性。MAE ≤ 8、波动 ≤ 5 视为通过；不通过时以非零状态退出。
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services import interviewer  # noqa: E402

# 7 类题型 × 3 档难度：题目模板 + 参考回答 + 可接受分数区间。
CATEGORY_QUESTIONS = {
    "self_intro": "请先做一个简短的自我介绍。",
    "project": "介绍一个你主导的项目，说明目标、你的动作和结果。",
    "technical": "解释一下你熟悉的一项技术，以及它解决了什么问题。",
    "design": "设计一个面向新用户的功能，说明核心流程与取舍。",
    "collab": "讲一次你和同事意见不一致的经历，最后怎么解决的。",
    "problem_solving": "遇到线上故障时，你会如何定位和止损？",
    "motivation": "为什么选择这个岗位，未来三年你希望成长为什么样？",
}

# 每类给三条回答，覆盖低/中/高完成度；区间按人工标注的可接受范围给出。
ANSWERS = {
    "self_intro": [
        ("我做过开发，平时写代码，也会和同事沟通。", (15, 45)),
        ("我有三年后端开发经验，主要负责订单系统，熟悉 Java 与 MySQL；做过一次接口性能优化。", (35, 70)),
        ("我有五年后端经验，主导过订单系统重构：通过拆分服务与索引优化，把接口响应从 320ms 降到 90ms，并沉淀了监控告警流程。", (65, 95)),
    ],
    "project": [
        ("我参加过一个项目，大家分工完成了上线。", (15, 45)),
        ("我负责一个内部工具项目，先梳理需求，再和设计研发排期，最后按期上线。", (35, 70)),
        ("我主导一个工具类产品 0-1：先访谈 20 位用户提炼痛点，再用埋点验证假设，三个月活跃提升 40%，并复盘了留存漏斗。", (65, 95)),
    ],
    "technical": [
        ("我知道缓存可以提高速度，具体没有深入用过。", (15, 45)),
        ("我用过 Redis 做缓存，能减少数据库压力，也了解过期策略。", (35, 70)),
        ("我用 Redis 缓存热点数据：按读写比例选择缓存粒度，设置随机过期避免雪崩，并用互斥锁处理击穿，线上命中率 92%。", (65, 95)),
    ],
    "design": [
        ("我会先做一个页面，把功能放上去让用户用。", (15, 45)),
        ("我会先调研用户需求，画出主流程，再和设计研发确认后上线。", (35, 70)),
        ("先定义新用户的核心任务，用旅程图拆出首次成功路径；主流程只保留三步，把次要功能延后，并用埋点看首日完成率。", (65, 95)),
    ],
    "collab": [
        ("同事不同意时我就听他的，避免冲突。", (15, 45)),
        ("我和同事意见不同，后来把各自理由列出来，讨论后选了更稳妥的方案。", (35, 70)),
        ("我和研发对上线节奏有分歧：我先把风险按影响排序，用数据说明延期成本，最后约定灰度方案，既保质量也按期发布。", (65, 95)),
    ],
    "problem_solving": [
        ("我会先重启服务，看看能不能恢复。", (15, 45)),
        ("我会先看监控和日志，定位原因后修复，再通知相关同事。", (35, 70)),
        ("先止血：回滚最近变更并按影响面切流；再定位：用链路追踪和日志缩小范围，确认根因后补回归与告警，最后复盘改进。", (65, 95)),
    ],
    "motivation": [
        ("我觉得这个岗位挺好的，想试试。", (15, 45)),
        ("我比较喜欢这个方向，也希望在团队里继续积累项目经验。", (35, 70)),
        ("我过去三年一直在做同类业务，最擅长把模糊需求拆成可交付方案；希望未来三年成长为能独立负责业务线的产品负责人。", (65, 95)),
    ],
}

DIFFICULTIES = ("basic", "mid", "hard")


def _question(category: str, difficulty: str) -> dict:
    return {
        "text": CATEGORY_QUESTIONS[category],
        "category": category,
        "difficulty": difficulty,
        "dimension": "technical_depth",
        "skill_tags": [],
    }


def _spearman(left: list[float], right: list[float]) -> float:
    if len(left) < 2:
        return 0.0

    def ranks(values: list[float]) -> list[float]:
        order = sorted(range(len(values)), key=lambda index: values[index])
        result = [0.0] * len(values)
        for rank, index in enumerate(order, start=1):
            result[index] = float(rank)
        return result

    a, b = ranks(left), ranks(right)
    mean_a = sum(a) / len(a)
    mean_b = sum(b) / len(b)
    numerator = sum((x - mean_a) * (y - mean_b) for x, y in zip(a, b))
    denominator = (
        sum((x - mean_a) ** 2 for x in a) * sum((y - mean_b) ** 2 for y in b)
    ) ** 0.5
    return numerator / denominator if denominator else 0.0


def run() -> dict:
    rows = []
    expected_values: list[float] = []
    score_values: list[float] = []
    for category, answers in ANSWERS.items():
        for index, (answer, (low, high)) in enumerate(answers):
            difficulty = DIFFICULTIES[index % len(DIFFICULTIES)]
            question = _question(category, difficulty)
            runs = [interviewer._score_rule(question, answer)["score"] for _ in range(3)]
            score = sum(runs) / len(runs)
            # 标注是可接受区间：落在区间内记 0 误差，越界才计距离。
            deviation = max(low - score, score - high, 0)
            rows.append(
                {
                    "category": category,
                    "difficulty": difficulty,
                    "answer": answer,
                    "expected": [low, high],
                    "score": score,
                    "deviation": round(deviation, 2),
                    "variation": max(runs) - min(runs),
                }
            )
            expected_values.append((low + high) / 2)
            score_values.append(score)

    mae = round(sum(row["deviation"] for row in rows) / len(rows), 2)
    max_variation = max(row["variation"] for row in rows)
    correlation = round(_spearman(expected_values, score_values), 3)
    return {
        "samples": len(rows),
        "mae": mae,
        "max_variation": max_variation,
        "rank_correlation": correlation,
        "thresholds": {"mae": 8, "variation": 5},
        "passed": mae <= 8 and max_variation <= 5,
        "rows": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="规则评分校准")
    parser.add_argument("--json", action="store_true", help="输出完整 JSON")
    args = parser.parse_args()
    report = run()
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(
            f"样本 {report['samples']} 条 | MAE {report['mae']} | "
            f"最大波动 {report['max_variation']} | 排序相关 {report['rank_correlation']}"
        )
        for row in report["rows"]:
            if row["deviation"] > 8:
                print(
                    f"  偏差偏大：{row['category']} 规则 {row['score']} "
                    f"标注 {row['expected']} 偏差 {row['deviation']}"
                )
        print("通过" if report["passed"] else "未通过：需要调整规则阈值")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
