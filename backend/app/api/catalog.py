"""岗位题目与评分点公开样例：免登录只读，用于对外说明出题口径与来源。

数据来自 app/data/job_catalog.json，与题库、出题引擎解耦：
这里展示的是按公开资料整理的练习样例，不参与真实面试出题。
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Query

from ..models import error_response

router = APIRouter(prefix="/api/catalog", tags=["catalog"])

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
DATA_FILE = DATA_DIR / "job_catalog.json"
DATA_FILE_EN = DATA_DIR / "job_catalog_en.json"


@lru_cache(maxsize=1)
def _payload() -> dict:
    with DATA_FILE.open("r", encoding="utf-8") as handle:
        return json.load(handle)


@lru_cache(maxsize=1)
def _payload_en() -> dict:
    if not DATA_FILE_EN.exists():
        return {}
    with DATA_FILE_EN.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _tier_map(payload: dict) -> dict[str, dict]:
    return {item["key"]: item for item in payload.get("source_tiers", [])}


def _job_summary(job: dict, tiers: dict[str, dict], localized: dict | None = None) -> dict:
    counts: dict[str, int] = {}
    for question in job.get("questions", []):
        key = question.get("source") or "generated"
        counts[key] = counts.get(key, 0) + 1
    localized = localized or {}
    return {
        "id": job["id"],
        "title": job["title"],
        "title_en": job.get("title_en") or job["title"],
        "domain": localized.get("domain") or job.get("domain", ""),
        "industry": localized.get("industry") or job.get("industry", ""),
        "summary": localized.get("summary") or job.get("summary", ""),
        "skills": localized.get("skills") or job.get("skills", []),
        "question_count": len(job.get("questions", [])),
        # 按固定顺序返回来源分布，前端无需再排序。
        "sources": [
            {
                "key": key,
                "label": item.get("label", key),
                "label_en": item.get("label_en") or item.get("label", key),
                "count": counts.get(key, 0),
            }
            for key, item in tiers.items()
            if counts.get(key, 0)
        ],
    }


@router.get("/jobs")
def list_jobs(lang: str = Query("")):
    """岗位样例列表：含来源分级说明、覆盖率口径与反馈处理时效。"""
    payload = _payload()
    tiers = _tier_map(payload)
    english = _payload_en() if lang.lower().startswith("en") else {}
    localized_jobs = english.get("jobs") or {}
    jobs = [
        _job_summary(job, tiers, localized_jobs.get(job["id"]))
        for job in payload.get("jobs", [])
    ]
    return {
        "items": jobs,
        "total": len(jobs),
        "version": payload.get("version"),
        "updated_at": payload.get("updated_at"),
        "feedback_sla_days": int(payload.get("feedback_sla_days") or 7),
        "coverage_statement": english.get("coverage_statement")
        or payload.get("coverage_statement", ""),
        "source_tiers": [
            {
                "key": item["key"],
                "label": item.get("label", item["key"]),
                "label_en": item.get("label_en") or item.get("label", item["key"]),
                "note": item.get("note", ""),
                "note_en": item.get("note_en") or item.get("note", ""),
            }
            for item in payload.get("source_tiers", [])
        ],
    }


@router.get("/jobs/{job_id}")
def get_job(job_id: str, lang: str = Query("")):
    """单个岗位的题目与评分点；每题带来源分级与每点评分依据。"""
    payload = _payload()
    tiers = _tier_map(payload)
    job = next((item for item in payload.get("jobs", []) if item["id"] == job_id), None)
    if job is None:
        return error_response("NOT_FOUND", "岗位样例不存在", 404)
    english = _payload_en() if lang.lower().startswith("en") else {}
    localized = (english.get("jobs") or {}).get(job_id) or {}
    localized_questions = localized.get("questions") or {}
    questions = []
    for question in job.get("questions", []):
        key = question.get("source") or "generated"
        tier = tiers.get(key, {})
        translation = localized_questions.get(question["id"]) or {}
        points = question.get("scoring_points", [])
        points_en = translation.get("points") or []
        evidence_en = translation.get("evidence") or []
        if translation:
            translated_points = []
            for index, point in enumerate(points):
                translated_points.append(
                    {
                        **point,
                        "point": points_en[index] if index < len(points_en) else point["point"],
                        "evidence": evidence_en[index]
                        if index < len(evidence_en)
                        else point.get("evidence", ""),
                    }
                )
            points = translated_points
        questions.append(
            {
                "id": question["id"],
                "text": translation.get("text") or question["text"],
                "dimension": question.get("dimension", ""),
                "difficulty": question.get("difficulty", ""),
                "source": {
                    "key": key,
                    "label": tier.get("label", key),
                    "label_en": tier.get("label_en") or tier.get("label", key),
                    "note": tier.get("note", ""),
                    "note_en": tier.get("note_en") or tier.get("note", ""),
                },
                "scoring_points": points,
            }
        )
    return {
        **_job_summary(job, tiers, localized),
        "feedback_sla_days": int(payload.get("feedback_sla_days") or 7),
        "coverage_statement": english.get("coverage_statement")
        or payload.get("coverage_statement", ""),
        "questions": questions,
    }
