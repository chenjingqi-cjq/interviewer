"""蒸馏数据管线：生成评分 / 追问 / 报告三类 SFT 数据，并执行质量闸门。

用法（在 backend 目录执行）：
    python scripts/distill/build_distill_data.py                 # 规则基线自蒸馏
    python scripts/distill/build_distill_data.py --teacher       # 教师模型通道（需配置）
    python scripts/distill/build_distill_data.py --teacher --base-url http://127.0.0.1:8001/v1 --model Qwen2.5-7B-Instruct

教师通道复用 OpenAI 兼容接口：--base-url / --model / --key 会写入
LLM_BASE_URL / LLM_MODEL / LLM_API_KEY，并关闭 DEMO_MODE。教师模型建议
使用本地量化部署（vLLM / llama.cpp / Ollama OpenAI 兼容层）。

产物目录 backend/data/distill：
    scoring.jsonl / followup.jsonl / report.jsonl / stats.json
每条样本为 chat 格式 messages + task + meta，可直接用于 QLoRA SFT。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

OUT_DIR = BACKEND_DIR / "data" / "distill"
CASES = [
    {"job": "后端开发工程师", "jd": "负责高并发接口与微服务架构", "skills": ["MySQL", "Redis", "微服务", "高并发"]},
    {"job": "前端开发工程师", "jd": "负责页面性能与 HTTP 接口联调", "skills": ["HTTP", "性能", "团队协作"]},
    {"job": "测试工程师", "jd": "负责接口测试与线上监控", "skills": ["MySQL", "监控", "解决问题"]},
    {"job": "运维工程师", "jd": "负责容器化部署与线上监控", "skills": ["Docker", "Kubernetes", "监控"]},
    {"job": "项目经理", "jd": "负责项目计划与跨部门协作", "skills": ["项目管理", "跨部门协作", "沟通协调"]},
    {"job": "水产养殖技术员", "jd": "负责池塘养殖管理与水质调控", "skills": ["养殖管理", "水质调控", "育苗"]},
    {"job": "水生兽医", "jd": "负责鱼病诊断、疫苗与兽药使用", "skills": ["鱼病学", "病原微生物", "疫苗"]},
    {"job": "水质检测员", "jd": "负责水质检测与生物安全管理", "skills": ["水质检测", "亚硝酸盐", "生物安全"]},
]

SCORING_SYSTEM = (
    "你是资深技术面试官，请对候选人的作答进行评分，并给出追问缺口分类。"
    "只输出 JSON。"
)
FOLLOWUP_SYSTEM = (
    "你是资深技术面试官，请根据候选人作答中的短板生成一条针对性追问。只输出 JSON。"
)
REPORT_SYSTEM = (
    "你是复盘教练，请基于逐题得分、追问缺口与知识点标签生成可执行的面试报告。只输出 JSON。"
)


def _answer_variants(question: dict) -> list[tuple[str, str]]:
    tags = [str(tag) for tag in (question.get("skill_tags") or [])]
    term = tags[0] if tags else str(question.get("category") or "这个领域")
    domain_term = "水质" if (question.get("domain") or "it") == "aquatic" else "接口"
    return [
        (
            "weak",
            f"我对{term}有一些了解，平时也会接触{domain_term}相关的工作，"
            "主要按需求完成任务，遇到问题会及时和同事沟通处理，"
            "但还没有系统总结过具体的做法、取舍和最终效果。",
        ),
        (
            "mid",
            f"围绕{term}，我参与过相关需求，先梳理约束再和同事对齐方案，"
            "过程中做了一些取舍，最终按时交付，但量化结果记录得不完整。",
        ),
        (
            "strong",
            f"首先我会围绕{term}拆解目标和约束，其次对比两种方案的收益与风险，"
            "最后用数据验收：把平均耗时从 300 毫秒降到 90 毫秒，覆盖率提升到 95%，"
            "并补充监控告警，确保上线后可以持续观测。",
        ),
    ]


def _sample_output(sample: dict) -> dict:
    try:
        return json.loads(sample["messages"][-1]["content"])
    except (KeyError, IndexError, json.JSONDecodeError, TypeError):
        return {}


def _quality_scoring(sample: dict) -> tuple[bool, str]:
    output = _sample_output(sample)
    if not isinstance(output.get("score"), int) or not 0 <= output["score"] <= 100:
        return False, "score 非法"
    for key in ("strengths", "improvements"):
        value = output.get(key)
        if not isinstance(value, list) or not value or not all(str(item).strip() for item in value):
            return False, f"{key} 为空"
    gap = output.get("gap")
    if gap is not None and gap not in {"evidence", "structure", "depth", "job_match"}:
        return False, "gap 非法"
    if len(str(sample["messages"][1]["content"])) < 30:
        return False, "输入过短"
    return True, ""


def _quality_followup(sample: dict) -> tuple[bool, str]:
    output = _sample_output(sample)
    text = str(output.get("text") or "").strip()
    if len(text) < 12:
        return False, "追问过短"
    if output.get("gap") not in {"evidence", "structure", "depth", "job_match"}:
        return False, "缺口缺失"
    if "「" not in text or "」" not in text:
        return False, "追问未引用技术词"
    return True, ""


def _quality_report(sample: dict) -> tuple[bool, str]:
    output = _sample_output(sample)
    if not isinstance(output.get("total_score"), int) or not 0 <= output["total_score"] <= 100:
        return False, "总分非法"
    dims = output.get("dimension_scores")
    if not isinstance(dims, dict) or len(dims) < 6:
        return False, "维度不足"
    suggestions = output.get("suggestions")
    if not isinstance(suggestions, list) or len(suggestions) < 2:
        return False, "建议不足"
    if not any(re.search(r"(补强|训练|优化|复盘|练习|整理|补充|\d)", str(item)) for item in suggestions):
        return False, "建议不可执行"
    return True, ""


QUALITY_GATES = {
    "scoring": _quality_scoring,
    "followup": _quality_followup,
    "report": _quality_report,
}


def _chat(system: str, user: str, output: dict, task: str, meta: dict) -> dict:
    return {
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
            {"role": "assistant", "content": json.dumps(output, ensure_ascii=False)},
        ],
        "task": task,
        "meta": meta,
    }


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def _build(teacher: bool) -> dict:
    from app.services import interviewer

    scoring_rows, followup_rows, report_rows = [], [], []
    rejected = {"scoring": [], "followup": [], "report": []}
    seen = set()

    for case in CASES:
        questions, engine = interviewer.generate_questions(
            {"skills": case["skills"]},
            case["jd"],
            6,
            domain="aquatic" if "水产" in case["job"] or "水生" in case["job"] or "水质" in case["job"] else "it",
            mode="standard",
            difficulty="adaptive",
        )
        for question in questions:
            for level, answer in _answer_variants(question):
                result = interviewer.evaluate_answer(question, answer, "standard")
                output = {
                    "score": int(result.get("score") or 0),
                    "strengths": list(result.get("strengths") or []),
                    "improvements": list(result.get("improvements") or []),
                    "gap": (result.get("follow_up") or {}).get("gap"),
                    "gap_label": (result.get("follow_up") or {}).get("gap_label"),
                }
                user = (
                    f"题目类别：{question.get('category')}\n"
                    f"题目：{question.get('text')}\n"
                    f"作答提示：{question.get('hint') or '无'}\n"
                    f"候选人回答：\n{answer}"
                )
                meta = {
                    "job": case["job"],
                    "domain": question.get("domain") or "it",
                    "level": level,
                    "engine": result.get("engine"),
                    "question_id": question.get("id"),
                }
                key = ("scoring", question.get("text"), answer)
                if key in seen:
                    continue
                seen.add(key)
                sample = _chat(SCORING_SYSTEM, user, output, "scoring", meta)
                ok, reason = QUALITY_GATES["scoring"](sample)
                if ok:
                    scoring_rows.append(sample)
                else:
                    rejected["scoring"].append({"key": key[1], "reason": reason})

                follow_up = result.get("follow_up")
                if follow_up:
                    fu_output = {
                        "text": follow_up.get("text"),
                        "gap": follow_up.get("gap"),
                        "gap_label": follow_up.get("gap_label"),
                        "reason": follow_up.get("reason"),
                    }
                    fu_user = (
                        f"题目：{question.get('text')}\n"
                        f"候选人回答：\n{answer}\n"
                        f"评分：{output['score']}\n"
                        "请针对最短板生成一条追问。"
                    )
                    fu_sample = _chat(
                        FOLLOWUP_SYSTEM, fu_user, fu_output, "followup",
                        {"job": case["job"], "engine": result.get("engine")},
                    )
                    ok, reason = QUALITY_GATES["followup"](fu_sample)
                    if ok:
                        followup_rows.append(fu_sample)
                    else:
                        rejected["followup"].append({"question": question.get("text"), "reason": reason})

        # 报告样本：用弱作答构造一份完整报告上下文。
        report_questions = []
        for question in questions:
            weak = _answer_variants(question)[0][1]
            result = interviewer.evaluate_answer(question, weak, "standard")
            item = dict(question)
            item["answer_text"] = weak
            item["answer_score"] = int(result.get("score") or 0)
            item["follow_up"] = result.get("follow_up")
            item["follow_up2"] = None
            report_questions.append(item)
        report = interviewer.build_report(
            {"id": 0, "question_total": len(report_questions), "jd_text": case["jd"]},
            report_questions,
        )
        dims = report.get("dimension_scores") or {}
        output = {
            "total_score": int(report.get("total_score") or 0),
            "dimension_scores": dims,
            "strengths": report.get("strengths") or [],
            "weaknesses": report.get("weaknesses") or [],
            "suggestions": report.get("suggestions") or [],
            "knowledge_points": (report.get("extra") or {}).get("knowledge_points") or [],
        }
        user = (
            f"岗位：{case['job']}\nJD：{case['jd']}\n"
            f"逐题证据：\n"
            + "\n".join(
                f"第{index}题 {item.get('category')} 得分 {item.get('answer_score')}"
                for index, item in enumerate(report_questions, start=1)
            )
        )
        sample = _chat(REPORT_SYSTEM, user, output, "report", {"job": case["job"], "engine": report.get("engine")})
        ok, reason = QUALITY_GATES["report"](sample)
        if ok:
            report_rows.append(sample)
        else:
            rejected["report"].append({"job": case["job"], "reason": reason})

    return {
        "teacher": teacher,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "questions_engine": engine,
        "counts": {
            "scoring": len(scoring_rows),
            "followup": len(followup_rows),
            "report": len(report_rows),
        },
        "rejected": {key: len(value) for key, value in rejected.items()},
        "rejected_samples": {key: value[:5] for key, value in rejected.items()},
        "rows": {
            "scoring": scoring_rows,
            "followup": followup_rows,
            "report": report_rows,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="构建蒸馏 SFT 数据")
    parser.add_argument("--teacher", action="store_true", help="使用教师模型通道")
    parser.add_argument("--base-url", default="", help="教师 OpenAI 兼容地址")
    parser.add_argument("--model", default="", help="教师模型名")
    parser.add_argument("--key", default="", help="教师接口密钥（本地服务可留空）")
    args = parser.parse_args()

    import logging

    logging.getLogger("app.llm").setLevel(logging.ERROR)

    if args.teacher:
        os.environ.pop("DEMO_MODE", None)
        os.environ["LLM_ENGINE"] = "teacher"
        if args.base_url:
            os.environ["LLM_BASE_URL"] = args.base_url
        if args.model:
            os.environ["LLM_MODEL"] = args.model
        if args.key:
            os.environ["LLM_API_KEY"] = args.key
    else:
        os.environ["DEMO_MODE"] = "1"
        os.environ.pop("LLM_ENGINE", None)

    data = _build(args.teacher)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    _write_jsonl(OUT_DIR / "scoring.jsonl", data["rows"]["scoring"])
    _write_jsonl(OUT_DIR / "followup.jsonl", data["rows"]["followup"])
    _write_jsonl(OUT_DIR / "report.jsonl", data["rows"]["report"])
    stats = {key: value for key, value in data.items() if key != "rows"}
    (OUT_DIR / "stats.json").write_text(
        json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print(
        f"[distill] teacher={data['teacher']} 评分 {data['counts']['scoring']} 条，"
        f"追问 {data['counts']['followup']} 条，报告 {data['counts']['report']} 条，"
        f"剔除 {data['rejected']}，输出目录 {OUT_DIR}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
