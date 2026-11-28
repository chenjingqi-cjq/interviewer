"""行业覆盖公共接口：免登录只读聚合岗位与题库的领域覆盖情况。

数据全部实时聚合自 positions 与 question_bank_items（status='approved'），
不落地汇总表，保证页面数字与数据库一致。
"""

from __future__ import annotations

from fastapi import APIRouter

from ..db import db_session

router = APIRouter(prefix="/api/public", tags=["public"])

# 与 question_bank.QUESTION_CATEGORIES 保持一致，保证 by_type 始终返回固定字段。
QUESTION_TYPES = (
    "technical",
    "design",
    "problem_solving",
    "collab",
    "project",
    "motivation",
    "self_intro",
)


def _empty_questions() -> dict:
    return {"total": 0, "by_type": {question_type: 0 for question_type in QUESTION_TYPES}}


@router.get("/coverage")
def public_coverage():
    """返回按领域聚合的岗位数、题量、题型分布与全站总计（按岗位数降序）。"""
    with db_session() as conn:
        position_rows = conn.execute(
            "SELECT domain, industry, COUNT(*) AS cnt FROM positions "
            "GROUP BY domain, industry"
        ).fetchall()
        question_rows = conn.execute(
            "SELECT domain, type, COUNT(*) AS cnt FROM question_bank_items "
            "WHERE status = 'approved' GROUP BY domain, type"
        ).fetchall()

    # domain -> 岗位数与各行业岗位数，用于挑出该领域的主导行业作为展示标签。
    position_stats: dict[str, dict] = {}
    for row in position_rows:
        domain = (row["domain"] or "").strip() or "it"
        industry = (row["industry"] or "").strip()
        count = int(row["cnt"] or 0)
        entry = position_stats.setdefault(
            domain, {"positions": 0, "industry_counts": {}}
        )
        entry["positions"] += count
        if industry:
            entry["industry_counts"][industry] = (
                entry["industry_counts"].get(industry, 0) + count
            )

    # domain -> 题量与题型分布。
    question_stats: dict[str, dict] = {}
    for row in question_rows:
        domain = (row["domain"] or "").strip() or "it"
        question_type = (row["type"] or "").strip()
        count = int(row["cnt"] or 0)
        entry = question_stats.setdefault(domain, _empty_questions())
        entry["total"] += count
        if question_type in entry["by_type"]:
            entry["by_type"][question_type] += count

    domains: list[dict] = []
    for domain in set(position_stats) | set(question_stats):
        position_entry = position_stats.get(domain) or {"positions": 0, "industry_counts": {}}
        question_entry = question_stats.get(domain) or _empty_questions()
        # 主导行业：该领域下岗位数最多的行业；并列时取字典序，保证结果稳定。
        industry_counts = position_entry["industry_counts"]
        industry = (
            sorted(industry_counts.items(), key=lambda item: (-item[1], item[0]))[0][0]
            if industry_counts
            else ""
        )
        domains.append(
            {
                "domain": domain,
                "industry": industry,
                "positions": int(position_entry["positions"]),
                "questions": int(question_entry["total"]),
                "by_type": dict(question_entry["by_type"]),
            }
        )

    # 按岗位数降序；岗位数相同按题量、领域名兜底，避免刷新时顺序抖动。
    domains.sort(key=lambda item: (-item["positions"], -item["questions"], item["domain"]))

    industries = {
        (row["industry"] or "").strip()
        for row in position_rows
        if (row["industry"] or "").strip()
    }
    totals = {
        "positions": sum(item["positions"] for item in domains),
        "questions": sum(item["questions"] for item in domains),
        "industries": len(industries),
        "domains": len(domains),
    }
    return {"domains": domains, "totals": totals}
