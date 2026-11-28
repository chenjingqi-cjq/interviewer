"""岗位库：关键词与条件筛选、列表分页、详情与岗位分析摘要。"""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, Query

from ..db import db_session, loads
from ..models import error_response
from ..services.resume_parser import match_skills
from .auth import current_user

router = APIRouter(prefix="/api/positions", tags=["positions"])

_IGNORED_VALUES = {"", "不限", "全部", "all", "any"}
_YEARS_RE = re.compile(r"(\d+)\s*年以上")
_EDUCATION_TERMS = ("博士", "硕士", "本科", "大专", "中专", "高中")


def _clean(value: str | None) -> str:
    value = (value or "").strip()
    return "" if value.lower() in _IGNORED_VALUES else value


def _position_item(row) -> dict:
    return {
        "id": row["id"],
        "title": row["title"],
        "company": row["company"],
        "industry": row["industry"],
        "city": row["city"],
        "education": row["education"],
        "experience": row["experience"],
        "skills": loads(row["skills_json"], []) or [],
        "domain": row["domain"] or "it",
    }


def _filter_options(conn) -> dict:
    def distinct(column: str) -> list[str]:
        rows = conn.execute(
            f"SELECT DISTINCT {column} AS value FROM positions "
            f"WHERE status = 'active' AND {column} != '' ORDER BY {column}"
        ).fetchall()
        return [row["value"] for row in rows if row["value"]]

    return {
        "industries": distinct("industry"),
        "cities": distinct("city"),
        "educations": distinct("education"),
        "experiences": distinct("experience"),
    }


def _job_analysis(jd_text: str, skills: list[str]) -> dict:
    """规则提取岗位关键词、核心能力与需关注风险点。"""
    matched = match_skills(jd_text)
    keywords: list[str] = []
    for item in matched + skills:
        if item and item not in keywords:
            keywords.append(item)
    keywords = keywords[:10]

    requirement = ""
    index = jd_text.find("任职要求")
    if index >= 0:
        requirement = jd_text[index:]
    lines = [
        re.sub(r"^\s*(?:\d+[.、)]|[-•*])\s*", "", line).strip()
        for line in requirement.splitlines()
    ]
    core_abilities = [
        line for line in lines if len(line) >= 6 and "任职要求" not in line
    ][:4]
    if not core_abilities:
        core_abilities = [f"熟悉 {skill}" for skill in skills[:4]]

    risks: list[str] = []
    years = _YEARS_RE.search(jd_text)
    if years:
        risks.append(f"要求约 {years.group(1)} 年以上相关经验，请先确认年限是否匹配。")
    for term in _EDUCATION_TERMS:
        if term in jd_text:
            risks.append(f"学历要求 {term}，投递前请确认学历条件。")
            break
    if "优先" in jd_text:
        risks.append("JD 含加分项/优先条件，面试可能重点追问相关经历。")

    return {
        "keywords": keywords,
        "core_abilities": core_abilities,
        "risks": risks,
    }


@router.get("")
def list_positions(
    q: str = Query(""),
    industry: str = Query(""),
    city: str = Query(""),
    education: str = Query(""),
    experience: str = Query(""),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: dict = Depends(current_user),
):
    where = ["status = 'active'"]
    params: list[object] = []
    keyword = _clean(q)
    if keyword:
        like = f"%{keyword}%"
        where.append("(title LIKE ? OR company LIKE ? OR jd_text LIKE ?)")
        params.extend([like, like, like])
    for column, value in (
        ("industry", industry),
        ("city", city),
        ("education", education),
        ("experience", experience),
    ):
        cleaned = _clean(value)
        if cleaned:
            where.append(f"{column} = ?")
            params.append(cleaned)

    offset = (page - 1) * page_size
    with db_session() as conn:
        total = conn.execute(
            f"SELECT COUNT(*) AS count FROM positions WHERE {' AND '.join(where)}",
            params,
        ).fetchone()["count"]
        rows = conn.execute(
            "SELECT * FROM positions WHERE {} ORDER BY id ASC LIMIT ? OFFSET ?".format(
                " AND ".join(where)
            ),
            [*params, page_size, offset],
        ).fetchall()
        filters = _filter_options(conn)
    return {
        "items": [_position_item(row) for row in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "filters": filters,
    }


@router.get("/autocomplete")
def autocomplete_positions(
    q: str = Query(..., min_length=1, description="搜索关键词（岗位名称/公司/技能）"),
    limit: int = Query(15, ge=1, le=50, description="返回条数上限"),
    user: dict = Depends(current_user),
):
    """实时自动补全：按 title / company / skills 加权模糊匹配，返回排序后的候选。"""
    keyword = q.strip()
    like = f"%{keyword}%"
    # 用 UNION ALL 一次性取出所有命中，Python 端加权去重排序
    sql = (
        "SELECT id, title, company, domain, skills_json, "
        "(CASE WHEN title LIKE ? THEN 3 ELSE 0 END + "
        " CASE WHEN company LIKE ? THEN 2 ELSE 0 END + "
        " CASE WHEN skills_json LIKE ? THEN 1 ELSE 0 END) AS weight "
        "FROM positions "
        "WHERE status = 'active' "
        "AND (title LIKE ? OR company LIKE ? OR skills_json LIKE ?) "
        "ORDER BY weight DESC, id ASC "
        "LIMIT ?"
    )
    params = [like, like, like, like, like, like, limit]
    with db_session() as conn:
        rows = conn.execute(sql, params).fetchall()

    results = []
    seen_ids = set()
    for row in rows:
        pid = row["id"]
        if pid in seen_ids:
            continue
        seen_ids.add(pid)
        results.append({
            "id": pid,
            "title": row["title"],
            "company": row["company"] or "",
            "domain": row["domain"] or "it",
            "skills": loads(row["skills_json"], []) or [],
        })
    return results


@router.get("/filters")
def get_position_filters(user: dict = Depends(current_user)):
    with db_session() as conn:
        return _filter_options(conn)


@router.get("/{position_id}")
def get_position(position_id: int, user: dict = Depends(current_user)):
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM positions WHERE id = ? AND status = 'active'",
            (position_id,),
        ).fetchone()
    if row is None:
        return error_response("NOT_FOUND", "岗位不存在或已下架", 404)
    skills = loads(row["skills_json"], []) or []
    return {
        **_position_item(row),
        "jd_text": row["jd_text"],
        "status": row["status"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "analysis": _job_analysis(row["jd_text"], skills),
    }
