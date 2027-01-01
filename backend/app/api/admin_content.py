"""运营后台内容与平台能力：岗位、题库、知识点、模板、评分、敏感词、反馈、审计、漏斗、健康与备份。"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from ..db import db_session, dumps, loads
from ..models import error_response
from ..services import analytics, content_guard, metrics, retention, scheduler
from ..services import cache
from ..services.audit import write_audit
from ..services.cascade import purge_interviews
from ..services.job_domain import normalize_domain
from ..services.question_bank import QUESTION_CATEGORIES, job_family_of, normalize_category
from .auth import require_admin, require_permission, require_permission_view

MAX_QUESTION_IMPORT_BYTES = 5 * 1024 * 1024
MAX_QUESTION_IMPORT_ROWS = 5000

# 运营后台整体只对管理员开放；public_router 保持公开只读，不受影响。
router = APIRouter(
    prefix="/api/admin", tags=["admin-content"], dependencies=[Depends(require_admin)]
)
# 公开只读接口：无需管理员鉴权。字典与反馈墙分属不同前缀，故路由上写完整路径，
# 由 main 统一 include 一次即可，避免再引入一个需要单独注册的 router。
public_router = APIRouter(tags=["dicts"])

QUESTION_STATUSES = ("pending", "approved", "rejected", "offline")
DIFFICULTIES = ("basic", "mid", "hard")
# 抽题计划只认这几个类别，录成别的写法等于存了一条永远抽不到的题。
CATEGORY_HINT = "类别仅支持 " + " / ".join(QUESTION_CATEGORIES)
CSV_HEADERS = [
    "text",
    "hint",
    "reference_answer",
    "type",
    "difficulty",
    "skill_tags",
    "domain",
    "industry",
    "job_family",
]
FUNNEL_STEPS = [
    ("home_view", "首页访问"),
    ("entry_click", "点击体验入口"),
    ("prepare_start", "开始准备"),
    ("interview_created", "创建面试"),
    ("answer_first", "开始作答"),
    ("interview_finished", "完成面试"),
    ("report_viewed", "查看报告"),
    ("retry_from_report", "报告复练"),
]
# 3 分钟极速体验专属漏斗：从首页访问到查看报告，rate 统一相对 home_view。
EXPERIENCE_FUNNEL = [
    ("home_view", "首页访问"),
    ("entry_click", "点击体验入口"),
    ("quick_start", "开始极速体验"),
    ("answer_first", "开始作答"),
    ("interview_finished", "完成面试"),
    ("report_viewed", "查看报告"),
]


class PositionCreate(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    company: str = ""
    industry: str = ""
    city: str = ""
    education: str = ""
    experience: str = ""
    jd_text: str = ""
    skills: list[str] = Field(default_factory=list)
    domain: str = "it"


class PositionUpdate(BaseModel):
    title: str | None = None
    company: str | None = None
    industry: str | None = None
    city: str | None = None
    education: str | None = None
    experience: str | None = None
    jd_text: str | None = None
    skills: list[str] | None = None
    domain: str | None = None
    status: str | None = None


class QuestionCreate(BaseModel):
    text: str = Field(min_length=1)
    hint: str = ""
    reference_answer: str = ""
    type: str = "technical"
    difficulty: str = "mid"
    skill_tags: list[str] = Field(default_factory=list)
    knowledge_point_id: int | None = None
    domain: str | None = None
    industry: str = ""
    job_family: str = ""


class QuestionUpdate(BaseModel):
    text: str | None = None
    hint: str | None = None
    reference_answer: str | None = None
    type: str | None = None
    difficulty: str | None = None
    skill_tags: list[str] | None = None
    knowledge_point_id: int | None = None
    domain: str | None = None
    industry: str | None = None
    job_family: str | None = None


class ReviewRequest(BaseModel):
    status: str


class KnowledgeCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    parent_id: int | None = None
    description: str = ""
    domain: str = "it"
    tags: list[str] = Field(default_factory=list)


class KnowledgeUpdate(BaseModel):
    name: str | None = None
    parent_id: int | None = None
    description: str | None = None
    domain: str | None = None
    tags: list[str] | None = None


class TemplateCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    domain: str = "it"
    question_count: int = 6
    duration_minutes: int = 20
    difficulty: str = "adaptive"
    followup_layers: int = 1
    dimension_weights: dict = Field(default_factory=dict)
    opening_text: str = ""
    closing_text: str = ""


class TemplateUpdate(BaseModel):
    name: str | None = None
    domain: str | None = None
    question_count: int | None = None
    duration_minutes: int | None = None
    difficulty: str | None = None
    followup_layers: int | None = None
    dimension_weights: dict | None = None
    opening_text: str | None = None
    closing_text: str | None = None


class ScoringCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    dimension_weights: dict = Field(default_factory=dict)
    grade_ranges: list = Field(default_factory=list)
    report_modules: dict = Field(default_factory=dict)


class ScoringUpdate(BaseModel):
    name: str | None = None
    dimension_weights: dict | None = None
    grade_ranges: list | None = None
    report_modules: dict | None = None


class SensitiveWordCreate(BaseModel):
    word: str = Field(min_length=1, max_length=50)
    action: str = "block"


class FeedbackUpdate(BaseModel):
    status: str | None = None
    admin_reply: str | None = None
    # 是否允许该反馈展示到免登录反馈墙：0 否 / 1 是（沿用 BIGINT 存布尔的风格）。
    show_on_wall: int | None = None


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _weights_valid(weights: dict) -> bool:
    if not isinstance(weights, dict) or not weights:
        return False
    total = 0.0
    for value in weights.values():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return False
        if value < 0:
            return False
        total += float(value)
    return abs(total - 100) <= 0.5


def _position_dict(row) -> dict:
    return {
        "id": row["id"],
        "title": row["title"],
        "company": row["company"],
        "industry": row["industry"],
        "city": row["city"],
        "education": row["education"],
        "experience": row["experience"],
        "jd_text": row["jd_text"],
        "skills": loads(row["skills_json"], []) or [],
        "domain": row["domain"] or "it",
        "status": row["status"],
        "salary": row["salary"] or "",
        "source": row["source"] or "manual",
        "source_ref": row["source_ref"] or "",
        "source_url": row["source_url"] or "",
        "published_at": row["published_at"] or "",
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _question_dict(row) -> dict:
    return {
        "id": row["id"],
        "knowledge_point_id": row["knowledge_point_id"],
        "text": row["text"],
        "hint": row["hint"],
        "reference_answer": row["reference_answer"],
        "type": row["type"],
        "difficulty": row["difficulty"],
        "skill_tags": loads(row["skill_tags_json"], []) or [],
        "domain": row["domain"] if "domain" in row.keys() else "it",
        "industry": (row["industry"] if "industry" in row.keys() else "") or "",
        "job_family": (row["job_family"] if "job_family" in row.keys() else "") or "",
        "status": row["status"],
        "source": row["source"],
        "version": row["version"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _knowledge_dict(row) -> dict:
    return {
        "id": row["id"],
        "parent_id": row["parent_id"],
        "name": row["name"],
        "description": row["description"],
        "domain": row["domain"] or "it",
        "tags": loads(row["tags_json"], []) or [],
        "created_at": row["created_at"],
        "children": [],
    }


def _template_dict(row) -> dict:
    return {
        "id": row["id"],
        "name": row["name"],
        "domain": row["domain"] or "it",
        "question_count": row["question_count"],
        "duration_minutes": row["duration_minutes"],
        "difficulty": row["difficulty"],
        "followup_layers": row["followup_layers"],
        "dimension_weights": loads(row["dimension_weights_json"], {}) or {},
        "opening_text": row["opening_text"],
        "closing_text": row["closing_text"],
        "status": row["status"],
        "version": row["version"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _template_version_dict(row) -> dict:
    return {
        "id": row["id"],
        "template_id": row["template_id"],
        "version": row["version"],
        "name": row["name"],
        "domain": row["domain"],
        "question_count": row["question_count"],
        "duration_minutes": row["duration_minutes"],
        "difficulty": row["difficulty"],
        "followup_layers": row["followup_layers"],
        "dimension_weights": loads(row["dimension_weights_json"], {}) or {},
        "opening_text": row["opening_text"],
        "closing_text": row["closing_text"],
        "status": row["status"],
        "snapshot_at": row["snapshot_at"],
        "created_by": row["created_by"],
        "created_by_name": row["created_by_name"],
        "change_note": row["change_note"],
    }


def _snapshot_template(conn, row, created_by: int | None, change_note: str) -> None:
    """在模板变更前写入版本快照；同版本已存在时更新该快照（保持一版一份）。"""
    existing = conn.execute(
        "SELECT id FROM interview_template_versions WHERE template_id = ? AND version = ?",
        (row["id"], row["version"]),
    ).fetchone()
    if existing:
        conn.execute(
            "UPDATE interview_template_versions SET name = ?, domain = ?, "
            "question_count = ?, duration_minutes = ?, difficulty = ?, "
            "followup_layers = ?, dimension_weights_json = ?, opening_text = ?, "
            "closing_text = ?, status = ?, snapshot_at = ?, change_note = ? "
            "WHERE id = ?",
            (
                row["name"],
                row["domain"],
                row["question_count"],
                row["duration_minutes"],
                row["difficulty"],
                row["followup_layers"],
                row["dimension_weights_json"],
                row["opening_text"],
                row["closing_text"],
                row["status"],
                _now(),
                change_note,
                existing["id"],
            ),
        )
        return
    conn.execute(
        "INSERT INTO interview_template_versions (template_id, version, name, "
        "domain, question_count, duration_minutes, difficulty, followup_layers, "
        "dimension_weights_json, opening_text, closing_text, status, snapshot_at, "
        "created_by, created_by_name, change_note) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            row["id"],
            row["version"],
            row["name"],
            row["domain"],
            row["question_count"],
            row["duration_minutes"],
            row["difficulty"],
            row["followup_layers"],
            row["dimension_weights_json"],
            row["opening_text"],
            row["closing_text"],
            row["status"],
            _now(),
            created_by,
            "",
            change_note,
        ),
    )


def _scoring_dict(row) -> dict:
    return {
        "id": row["id"],
        "name": row["name"],
        "dimension_weights": loads(row["dimension_weights_json"], {}) or {},
        "grade_ranges": loads(row["grade_ranges_json"], []) or [],
        "report_modules": loads(row["report_modules_json"], {}) or {},
        "is_active": bool(row["is_active"]),
        "version": row["version"],
        "created_at": row["created_at"],
    }


def _paged(items: list, total: int, page: int, page_size: int) -> dict:
    return {"items": items, "total": total, "page": page, "page_size": page_size}


# ============================== 岗位 ==============================


@router.get("/positions")
def admin_list_positions(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status: str = Query(""),
    _admin: dict = Depends(require_permission_view("positions")),
):
    """岗位列表：默认包含已下架岗位，可按状态筛选。"""
    if status and status not in ("active", "offline"):
        return error_response("INVALID_ARGUMENT", "status 仅支持 active / offline", 422)
    where = "" if not status else "WHERE status = ?"
    params: list[object] = [status] if status else []
    offset = (page - 1) * page_size
    with db_session() as conn:
        total = conn.execute(
            f"SELECT COUNT(*) FROM positions {where}", params
        ).fetchone()[0]
        rows = conn.execute(
            f"SELECT * FROM positions {where} ORDER BY id DESC LIMIT ? OFFSET ?",
            [*params, page_size, offset],
        ).fetchall()
    return _paged([_position_dict(row) for row in rows], int(total), page, page_size)


@router.post("/positions", status_code=201)
def admin_create_position(
    payload: PositionCreate,
    admin: dict = Depends(require_permission("positions")),
):
    now = _now()
    with db_session() as conn:
        cursor = conn.execute(
            "INSERT INTO positions (title, company, industry, city, education, "
            "experience, jd_text, skills_json, domain, status, source, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', 'manual', ?, ?)",
            (
                payload.title.strip(),
                payload.company.strip(),
                payload.industry.strip(),
                payload.city.strip(),
                payload.education.strip(),
                payload.experience.strip(),
                payload.jd_text,
                dumps(payload.skills),
                payload.domain or "it",
                now,
                now,
            ),
        )
        position_id = int(cursor.lastrowid)
        row = conn.execute(
            "SELECT * FROM positions WHERE id = ?", (position_id,)
        ).fetchone()
    write_audit(admin["id"], "position_create", "position", position_id, {
        "title": payload.title,
    })
    cache.invalidate("positions:")
    return _position_dict(row)


@router.put("/positions/{position_id}")
def admin_update_position(
    position_id: int,
    payload: PositionUpdate,
    admin: dict = Depends(require_permission("positions")),
):
    updates: list[str] = []
    params: list[object] = []
    for field in (
        "title", "company", "industry", "city", "education", "experience",
        "jd_text", "domain", "status",
    ):
        value = getattr(payload, field)
        if value is None:
            continue
        if field == "status" and value not in ("active", "offline"):
            return error_response(
                "INVALID_ARGUMENT", "status 仅支持 active / offline", 422
            )
        updates.append(f"{field} = ?")
        params.append(value.strip() if field != "jd_text" else value)
    if payload.skills is not None:
        updates.append("skills_json = ?")
        params.append(dumps(payload.skills))
    if not updates:
        return error_response("INVALID_ARGUMENT", "至少提供一个待更新字段", 422)

    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM positions WHERE id = ?", (position_id,)
        ).fetchone()
        if row is None:
            return error_response("NOT_FOUND", "岗位不存在", 404)
        updates.append("updated_at = ?")
        params.extend([_now(), position_id])
        conn.execute(
            f"UPDATE positions SET {', '.join(updates)} WHERE id = ?", params
        )
        row = conn.execute(
            "SELECT * FROM positions WHERE id = ?", (position_id,)
        ).fetchone()
    write_audit(admin["id"], "position_update", "position", position_id, {
        "fields": [item.split(" = ")[0] for item in updates[:-1]],
    })
    cache.invalidate("positions:")
    return _position_dict(row)


@router.delete("/positions/{position_id}")
def admin_delete_position(
    position_id: int,
    admin: dict = Depends(require_permission("positions", "delete")),
):
    """删除岗位；存在同岗面试记录时仅置为 offline。"""
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM positions WHERE id = ?", (position_id,)
        ).fetchone()
        if row is None:
            return error_response("NOT_FOUND", "岗位不存在", 404)
        referenced = conn.execute(
            "SELECT COUNT(*) FROM interviews WHERE job_title = ?", (row["title"],)
        ).fetchone()[0]
        if referenced:
            conn.execute(
                "UPDATE positions SET status = 'offline', updated_at = ? WHERE id = ?",
                (_now(), position_id),
            )
            offlined = True
        else:
            conn.execute("DELETE FROM positions WHERE id = ?", (position_id,))
            offlined = False
    write_audit(
        admin["id"],
        "position_offline" if offlined else "position_delete",
        "position",
        position_id,
        {"title": row["title"], "interviews": int(referenced)},
    )
    cache.invalidate("positions:")
    return {"id": position_id, "offlined": offlined, "deleted": not offlined}


# ============================== 题库 ==============================


@router.get("/questions")
def admin_list_questions(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status: str = Query(""),
    difficulty: str = Query(""),
    type: str = Query(""),
    industry: str = Query(""),
    job_family: str = Query(""),
    q: str = Query(""),
    _admin: dict = Depends(require_permission_view("questions")),
):
    if status and status not in QUESTION_STATUSES:
        return error_response("INVALID_ARGUMENT", "题库状态不合法", 422)
    if difficulty and difficulty not in DIFFICULTIES:
        return error_response("INVALID_ARGUMENT", "难度仅支持 basic / mid / hard", 422)
    where: list[str] = []
    params: list[object] = []
    if status:
        where.append("status = ?")
        params.append(status)
    if difficulty:
        where.append("difficulty = ?")
        params.append(difficulty)
    if type:
        where.append("type = ?")
        params.append(type)
    if industry.strip():
        where.append("industry = ?")
        params.append(industry.strip()[:64])
    if job_family.strip():
        where.append("job_family = ?")
        params.append(job_family.strip()[:64])
    if q.strip():
        where.append("text LIKE ?")
        params.append(f"%{q.strip()}%")
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    offset = (page - 1) * page_size
    with db_session() as conn:
        total = conn.execute(
            f"SELECT COUNT(*) FROM question_bank_items {clause}", params
        ).fetchone()[0]
        rows = conn.execute(
            f"SELECT * FROM question_bank_items {clause} "
            "ORDER BY id DESC LIMIT ? OFFSET ?",
            [*params, page_size, offset],
        ).fetchall()
    return _paged([_question_dict(row) for row in rows], int(total), page, page_size)


def _resolve_question_domain(conn, knowledge_point_id, requested: str | None) -> str:
    if requested:
        # 存成 it / aquatic 之外的值，这条题就落在两个方向的池子之外，谁也抽不到。
        return normalize_domain(requested)
    if knowledge_point_id:
        kp = conn.execute(
            "SELECT domain FROM knowledge_points WHERE id = ?", (knowledge_point_id,)
        ).fetchone()
        if kp is not None and kp["domain"]:
            return kp["domain"]
    return "it"


@router.post("/questions", status_code=201)
def admin_create_question(
    payload: QuestionCreate,
    admin: dict = Depends(require_permission("questions")),
):
    text = payload.text.strip()
    if not text:
        return error_response("INVALID_ARGUMENT", "题干不能为空", 422)
    checked = content_guard.check_text(text)
    if checked["blocked"]:
        return error_response("CONTENT_BLOCKED", "题干包含敏感词，请修改后重试", 422)
    text = checked["masked_text"]
    difficulty = payload.difficulty if payload.difficulty in DIFFICULTIES else "mid"
    category = normalize_category(payload.type)
    if not category:
        return error_response("INVALID_ARGUMENT", CATEGORY_HINT, 422)
    now = _now()
    with db_session() as conn:
        if payload.knowledge_point_id is not None:
            exists = conn.execute(
                "SELECT 1 FROM knowledge_points WHERE id = ?",
                (payload.knowledge_point_id,),
            ).fetchone()
            if exists is None:
                return error_response("NOT_FOUND", "知识点不存在", 404)
        domain = _resolve_question_domain(conn, payload.knowledge_point_id, payload.domain)
        industry = (payload.industry or "").strip()[:64]
        family = (payload.job_family or "").strip()[:64]
        cursor = conn.execute(
            "INSERT INTO question_bank_items (knowledge_point_id, type, difficulty, "
            "text, hint, reference_answer, skill_tags_json, domain, industry, job_family, "
            "status, source, version, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, "
            "?, ?, 'pending', 'manual', 1, ?, ?)",
            (
                payload.knowledge_point_id,
                category,
                difficulty,
                text,
                payload.hint,
                payload.reference_answer,
                dumps(payload.skill_tags),
                domain,
                industry,
                family,
                now,
                now,
            ),
        )
        question_id = int(cursor.lastrowid)
        row = conn.execute(
            "SELECT * FROM question_bank_items WHERE id = ?", (question_id,)
        ).fetchone()
    return _question_dict(row)


@router.post("/questions/import")
async def admin_import_questions(
    file: UploadFile = File(...),
    _admin: dict = Depends(require_permission("questions")),
):
    """CSV 导入题库，逐行容错：缺字段的行计入 errors，不影响其他行。"""
    if file.size is not None and file.size > MAX_QUESTION_IMPORT_BYTES:
        return error_response("PAYLOAD_TOO_LARGE", "题库 CSV 不能超过 5MB", 413)
    raw = await file.read(MAX_QUESTION_IMPORT_BYTES + 1)
    if len(raw) > MAX_QUESTION_IMPORT_BYTES:
        return error_response("PAYLOAD_TOO_LARGE", "题库 CSV 不能超过 5MB", 413)
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return error_response("INVALID_ARGUMENT", "CSV 需为 UTF-8 编码", 422)
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames or "text" not in reader.fieldnames:
        return error_response(
            "INVALID_ARGUMENT", "CSV 表头需包含 text 字段", 422
        )
    if sum(1 for _ in reader) > MAX_QUESTION_IMPORT_ROWS:
        return error_response(
            "PAYLOAD_TOO_LARGE",
            f"题库 CSV 最多导入 {MAX_QUESTION_IMPORT_ROWS} 行",
            413,
        )
    reader = csv.DictReader(io.StringIO(text))

    imported = 0
    skipped = 0
    errors: list[dict] = []
    now = _now()
    with db_session() as conn:
        for index, row in enumerate(reader, start=2):
            text_value = (row.get("text") or "").strip()
            type_value = (row.get("type") or "").strip()
            if not text_value or not type_value:
                skipped += 1
                errors.append({
                    "row": index,
                    "message": "缺少必填字段 text 或 type",
                })
                continue
            category = normalize_category(type_value)
            if not category:
                skipped += 1
                errors.append({"row": index, "message": CATEGORY_HINT})
                continue
            checked = content_guard.check_text(text_value)
            if checked["blocked"]:
                skipped += 1
                errors.append({"row": index, "message": "题干命中敏感词"})
                continue
            difficulty = (row.get("difficulty") or "mid").strip()
            if difficulty not in DIFFICULTIES:
                difficulty = "mid"
            tags_text = (row.get("skill_tags") or "").strip()
            tags = [
                item.strip()
                for item in tags_text.replace("，", ",")
                .replace(";", ",")
                .replace("|", ",")
                .split(",")
                if item.strip()
            ]
            conn.execute(
                "INSERT INTO question_bank_items (knowledge_point_id, type, difficulty, "
                "text, hint, reference_answer, skill_tags_json, domain, industry, job_family, "
                "status, source, version, created_at, updated_at) VALUES (NULL, ?, ?, ?, ?, ?, "
                "?, ?, ?, ?, 'pending', 'import', 1, ?, ?)",
                (
                    category,
                    difficulty,
                    text_value,
                    row.get("hint") or "",
                    row.get("reference_answer") or "",
                    dumps(tags),
                    normalize_domain(row.get("domain") or ""),
                    (row.get("industry") or "").strip()[:64],
                    (row.get("job_family") or "").strip()[:64],
                    now,
                    now,
                ),
            )
            imported += 1
    return {"imported": imported, "skipped": skipped, "errors": errors}


QUALITY_SIGNALS = {
    "short": "题干过短",
    "no_reference": "缺少参考答案",
    "duplicate": "题干重复",
    "unused": "长期未被抽中",
    "score_abnormal": "平均得分异常",
    "sensitive": "命中敏感词",
}
BANK_ID_OFFSET = 10000


def _days_between(start: str | None, end: str | None = None) -> int | None:
    """计算两个 ISO 时间之间的天数；解析失败返回 None。"""
    try:
        first = datetime.fromisoformat(start or "")
        second = datetime.fromisoformat(end) if end else datetime.now()
        return max(0, (second - first).days)
    except (TypeError, ValueError):
        return None


@router.get("/questions/quality")
def admin_question_quality(
    days: int = Query(90, ge=7, le=365),
    signal: str = Query(""),
    limit: int = Query(200, ge=1, le=500),
    _admin: dict = Depends(require_permission_view("questions")),
):
    """题库质量聚合：只读，按短题、缺答案、重复、久未抽中、分数异常、敏感词标记。"""
    if signal and signal not in QUALITY_SIGNALS:
        return error_response("INVALID_ARGUMENT", "质量信号不合法", 422)
    cutoff = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM question_bank_items ORDER BY id").fetchall()
        used_rows = conn.execute(
            "SELECT q.bank_id, i.created_at AS interview_created_at, q.answer_score "
            "FROM questions q LEFT JOIN interviews i ON i.id = q.interview_id "
            "WHERE q.bank_id IS NOT NULL"
        ).fetchall()
        # 敏感词只取一次，避免逐题查库造成 N+1。
        word_rows = conn.execute("SELECT word, action FROM sensitive_words").fetchall()
    blocked_words = [
        (row["word"] or "").strip()
        for row in word_rows
        if (row["word"] or "").strip()
        and (row["action"] if row["action"] in ("block", "mask") else "block") == "block"
    ]

    usage: dict[int, int] = {}
    recent_usage: dict[int, int] = {}
    scores: dict[int, list[float]] = {}
    for row in used_rows:
        try:
            bank_id = int(row["bank_id"]) - BANK_ID_OFFSET
        except (TypeError, ValueError):
            continue
        usage[bank_id] = usage.get(bank_id, 0) + 1
        if (row["interview_created_at"] or "") >= cutoff:
            recent_usage[bank_id] = recent_usage.get(bank_id, 0) + 1
        if row["answer_score"] is not None:
            scores.setdefault(bank_id, []).append(float(row["answer_score"]))

    text_counts: dict[str, int] = {}
    for row in rows:
        digest = hashlib.sha1((row["text"] or "").strip().encode("utf-8")).hexdigest()
        text_counts[digest] = text_counts.get(digest, 0) + 1

    items: list[dict] = []
    summary = {key: 0 for key in QUALITY_SIGNALS}
    for row in rows:
        text = (row["text"] or "").strip()
        digest = hashlib.sha1(text.encode("utf-8")).hexdigest()
        avg_score = (
            round(sum(scores[row["id"]]) / len(scores[row["id"]]), 1)
            if scores.get(row["id"])
            else None
        )
        signals: list[str] = []
        if len(text) < 12:
            signals.append("short")
        if not (row["reference_answer"] or "").strip():
            signals.append("no_reference")
        if text_counts.get(digest, 0) > 1:
            signals.append("duplicate")
        if not recent_usage.get(row["id"]) and (row["created_at"] or "") < cutoff:
            signals.append("unused")
        if avg_score is not None and len(scores[row["id"]]) >= 3 and (avg_score < 40 or avg_score > 95):
            signals.append("score_abnormal")
        if any(word in text for word in blocked_words):
            signals.append("sensitive")
        for key in signals:
            summary[key] += 1
        if not signals or (signal and signal not in signals):
            continue
        items.append(
            {
                "id": row["id"],
                "text": text,
                "hint": row["hint"] or "",
                "reference_answer": row["reference_answer"] or "",
                "skill_tags": loads(row["skill_tags_json"], []) or [],
                "knowledge_point_id": row["knowledge_point_id"],
                "type": row["type"],
                "difficulty": row["difficulty"],
                "status": row["status"],
                "domain": row["domain"] if "domain" in row.keys() else "it",
                "industry": (row["industry"] if "industry" in row.keys() else "") or "",
                "job_family": (row["job_family"] if "job_family" in row.keys() else "") or "",
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
                "age_days": _days_between(row["created_at"]),
                "offline_days": (
                    _days_between(row["created_at"], row["updated_at"])
                    if row["status"] in ("rejected", "offline")
                    else None
                ),
                "usage_count": usage.get(row["id"], 0),
                "avg_score": avg_score,
                "signals": signals,
                "signal_labels": [QUALITY_SIGNALS[key] for key in signals],
            }
        )
    return {
        "items": items[:limit],
        "total": len(items),
        "summary": summary,
        "days": days,
    }


def _csv_safe(value) -> str:
    """Excel 打开 CSV 时，以公式字符开头的单元格可能被执行；前置单引号中和。"""
    text = "" if value is None else str(value)
    if text[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


@router.get("/questions/export")
def admin_export_questions(_admin: dict = Depends(require_permission_view("questions"))):
    """导出全部题库为 CSV（带 BOM，便于 Excel 打开）。"""
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM question_bank_items ORDER BY id"
        ).fetchall()
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(CSV_HEADERS)
    for row in rows:
        writer.writerow([
            _csv_safe(row["text"]),
            _csv_safe(row["hint"]),
            _csv_safe(row["reference_answer"]),
            _csv_safe(row["type"]),
            _csv_safe(row["difficulty"]),
            _csv_safe("|".join(loads(row["skill_tags_json"], []) or [])),
            _csv_safe(row["domain"]),
            _csv_safe((row["industry"] if "industry" in row.keys() else "") or ""),
            _csv_safe((row["job_family"] if "job_family" in row.keys() else "") or ""),
        ])
    payload = ("\ufeff" + buffer.getvalue()).encode("utf-8")
    return Response(
        content=payload,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": "attachment; filename=question_bank.csv"
        },
    )


@router.put("/questions/{question_id}")
def admin_update_question(
    question_id: int,
    payload: QuestionUpdate,
    _admin: dict = Depends(require_permission("questions")),
):
    updates: list[str] = []
    params: list[object] = []
    for field in ("text", "hint", "reference_answer", "type", "domain", "industry", "job_family"):
        value = getattr(payload, field)
        if value is None:
            continue
        if field == "text":
            checked = content_guard.check_text(value)
            if checked["blocked"]:
                return error_response(
                    "CONTENT_BLOCKED", "题干包含敏感词，请修改后重试", 422
                )
            value = checked["masked_text"]
        elif field == "type":
            value = normalize_category(value)
            if not value:
                return error_response("INVALID_ARGUMENT", CATEGORY_HINT, 422)
        elif field == "domain":
            value = normalize_domain(value)
        elif field in ("industry", "job_family"):
            value = str(value).strip()[:64]
        updates.append(f"{field} = ?")
        params.append(value)
    if payload.difficulty is not None:
        if payload.difficulty not in DIFFICULTIES:
            return error_response(
                "INVALID_ARGUMENT", "难度仅支持 basic / mid / hard", 422
            )
        updates.append("difficulty = ?")
        params.append(payload.difficulty)
    if payload.skill_tags is not None:
        updates.append("skill_tags_json = ?")
        params.append(dumps(payload.skill_tags))
    if payload.knowledge_point_id is not None:
        updates.append("knowledge_point_id = ?")
        params.append(payload.knowledge_point_id or None)
    if not updates:
        return error_response("INVALID_ARGUMENT", "至少提供一个待更新字段", 422)

    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM question_bank_items WHERE id = ?", (question_id,)
        ).fetchone()
        if row is None:
            return error_response("NOT_FOUND", "题目不存在", 404)
        if payload.knowledge_point_id is not None:
            exists = conn.execute(
                "SELECT 1 FROM knowledge_points WHERE id = ?",
                (payload.knowledge_point_id,),
            ).fetchone()
            if exists is None:
                return error_response("NOT_FOUND", "知识点不存在", 404)
        updates.extend(["version = version + 1", "updated_at = ?"])
        params.extend([_now(), question_id])
        conn.execute(
            f"UPDATE question_bank_items SET {', '.join(updates)} WHERE id = ?",
            params,
        )
        row = conn.execute(
            "SELECT * FROM question_bank_items WHERE id = ?", (question_id,)
        ).fetchone()
    return _question_dict(row)


@router.delete("/questions/{question_id}")
def admin_delete_question(
    question_id: int,
    admin: dict = Depends(require_permission("questions", "delete")),
):
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM question_bank_items WHERE id = ?", (question_id,)
        ).fetchone()
        if row is None:
            return error_response("NOT_FOUND", "题目不存在", 404)
        conn.execute(
            "DELETE FROM question_bank_items WHERE id = ?", (question_id,)
        )
    write_audit(admin["id"], "question_delete", "question", question_id, {
        "text": row["text"][:50],
    })
    return {"id": question_id, "deleted": True}


@router.post("/questions/{question_id}/review")
def admin_review_question(
    question_id: int,
    payload: ReviewRequest,
    admin: dict = Depends(require_permission("questions")),
):
    if payload.status not in ("approved", "rejected", "offline"):
        return error_response(
            "INVALID_ARGUMENT", "审核状态仅支持 approved / rejected / offline", 422
        )
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM question_bank_items WHERE id = ?", (question_id,)
        ).fetchone()
        if row is None:
            return error_response("NOT_FOUND", "题目不存在", 404)
        old_status = row["status"]
        conn.execute(
            "UPDATE question_bank_items SET status = ?, updated_at = ? WHERE id = ?",
            (payload.status, _now(), question_id),
        )
        row = conn.execute(
            "SELECT * FROM question_bank_items WHERE id = ?", (question_id,)
        ).fetchone()
    write_audit(admin["id"], "question_review", "question", question_id, {
        "from": old_status,
        "to": payload.status,
    })
    return _question_dict(row)


# ============================== 知识点 ==============================


@router.get("/knowledge")
def admin_knowledge_tree(
    domain: str = Query(""),
    _admin: dict = Depends(require_permission_view("knowledge")),
):
    with db_session() as conn:
        if domain:
            rows = conn.execute(
                "SELECT * FROM knowledge_points WHERE domain = ? ORDER BY id", (domain,)
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM knowledge_points ORDER BY id"
            ).fetchall()
    nodes = {row["id"]: _knowledge_dict(row) for row in rows}
    roots: list[dict] = []
    for row in rows:
        node = nodes[row["id"]]
        parent = nodes.get(row["parent_id"])
        if parent is None:
            roots.append(node)
        else:
            parent["children"].append(node)
    return roots


@router.post("/knowledge", status_code=201)
def admin_create_knowledge(
    payload: KnowledgeCreate,
    _admin: dict = Depends(require_permission("knowledge")),
):
    with db_session() as conn:
        if payload.parent_id is not None:
            parent = conn.execute(
                "SELECT 1 FROM knowledge_points WHERE id = ?", (payload.parent_id,)
            ).fetchone()
            if parent is None:
                return error_response("NOT_FOUND", "父知识点不存在", 404)
        cursor = conn.execute(
            "INSERT INTO knowledge_points (parent_id, name, description, domain, "
            "tags_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                payload.parent_id,
                payload.name.strip(),
                payload.description,
                payload.domain or "it",
                dumps(payload.tags),
                _now(),
            ),
        )
        row = conn.execute(
            "SELECT * FROM knowledge_points WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()
    return _knowledge_dict(row)


def _is_descendant(conn, node_id: int, candidate_parent_id: int) -> bool:
    """判断 candidate_parent_id 是否为 node_id 的子孙，避免形成环。"""
    current = candidate_parent_id
    seen: set[int] = set()
    while current is not None and current not in seen:
        if current == node_id:
            return True
        seen.add(current)
        row = conn.execute(
            "SELECT parent_id FROM knowledge_points WHERE id = ?", (current,)
        ).fetchone()
        current = row["parent_id"] if row is not None else None
    return False


@router.put("/knowledge/{knowledge_id}")
def admin_update_knowledge(
    knowledge_id: int,
    payload: KnowledgeUpdate,
    _admin: dict = Depends(require_permission("knowledge")),
):
    updates: list[str] = []
    params: list[object] = []
    if payload.name is not None:
        name = payload.name.strip()
        if not name:
            return error_response("INVALID_ARGUMENT", "知识点名称不能为空", 422)
        updates.append("name = ?")
        params.append(name)
    if payload.description is not None:
        updates.append("description = ?")
        params.append(payload.description)
    if payload.domain is not None:
        updates.append("domain = ?")
        params.append(payload.domain or "it")
    if payload.tags is not None:
        updates.append("tags_json = ?")
        params.append(dumps(payload.tags))
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM knowledge_points WHERE id = ?", (knowledge_id,)
        ).fetchone()
        if row is None:
            return error_response("NOT_FOUND", "知识点不存在", 404)
        if payload.parent_id is not None:
            if payload.parent_id == knowledge_id:
                return error_response(
                    "KNOWLEDGE_IN_USE", "不能把知识点设为自己的子节点", 409
                )
            if _is_descendant(conn, knowledge_id, payload.parent_id):
                return error_response(
                    "KNOWLEDGE_IN_USE", "不能把子孙节点设为父节点", 409
                )
            updates.append("parent_id = ?")
            params.append(payload.parent_id)
        if not updates:
            return error_response("INVALID_ARGUMENT", "至少提供一个待更新字段", 422)
        params.append(knowledge_id)
        conn.execute(
            f"UPDATE knowledge_points SET {', '.join(updates)} WHERE id = ?", params
        )
        row = conn.execute(
            "SELECT * FROM knowledge_points WHERE id = ?", (knowledge_id,)
        ).fetchone()
    return _knowledge_dict(row)


@router.delete("/knowledge/{knowledge_id}")
def admin_delete_knowledge(
    knowledge_id: int,
    _admin: dict = Depends(require_permission("knowledge", "delete")),
):
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM knowledge_points WHERE id = ?", (knowledge_id,)
        ).fetchone()
        if row is None:
            return error_response("NOT_FOUND", "知识点不存在", 404)
        children = conn.execute(
            "SELECT COUNT(*) FROM knowledge_points WHERE parent_id = ?",
            (knowledge_id,),
        ).fetchone()[0]
        referenced = conn.execute(
            "SELECT COUNT(*) FROM question_bank_items WHERE knowledge_point_id = ?",
            (knowledge_id,),
        ).fetchone()[0]
        if children or referenced:
            return error_response(
                "KNOWLEDGE_IN_USE", "知识点存在子节点或已被题目引用，无法删除", 409
            )
        conn.execute("DELETE FROM knowledge_points WHERE id = ?", (knowledge_id,))
    return {"id": knowledge_id, "deleted": True}


# ============================== 面试模板 ==============================


def _validate_template_payload(payload) -> str | None:
    if getattr(payload, "question_count", None) is not None and payload.question_count < 1:
        return "题量必须大于 0"
    if (
        getattr(payload, "duration_minutes", None) is not None
        and payload.duration_minutes < 1
    ):
        return "时长必须大于 0"
    if getattr(payload, "followup_layers", None) is not None and payload.followup_layers < 0:
        return "追问层数不能为负数"
    return None


@router.get("/templates")
def admin_list_templates(
    status: str = Query(""),
    _admin: dict = Depends(require_permission_view("templates")),
):
    if status and status not in ("draft", "published", "offline"):
        return error_response("INVALID_ARGUMENT", "模板状态不合法", 422)
    where = "" if not status else "WHERE status = ?"
    params: list[object] = [status] if status else []
    with db_session() as conn:
        rows = conn.execute(
            f"SELECT * FROM interview_templates {where} ORDER BY id DESC", params
        ).fetchall()
    return [_template_dict(row) for row in rows]


@router.post("/templates", status_code=201)
def admin_create_template(
    payload: TemplateCreate,
    _admin: dict = Depends(require_permission("templates")),
):
    message = _validate_template_payload(payload)
    if message:
        return error_response("INVALID_ARGUMENT", message, 422)
    now = _now()
    with db_session() as conn:
        cursor = conn.execute(
            "INSERT INTO interview_templates (name, domain, question_count, "
            "duration_minutes, difficulty, followup_layers, dimension_weights_json, "
            "opening_text, closing_text, status, version, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft', 1, ?, ?)",
            (
                payload.name.strip(),
                payload.domain or "it",
                payload.question_count,
                payload.duration_minutes,
                payload.difficulty,
                payload.followup_layers,
                dumps(payload.dimension_weights),
                payload.opening_text,
                payload.closing_text,
                now,
                now,
            ),
        )
        row = conn.execute(
            "SELECT * FROM interview_templates WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()
    return _template_dict(row)


@router.put("/templates/{template_id}")
def admin_update_template(
    template_id: int,
    payload: TemplateUpdate,
    admin: dict = Depends(require_permission("templates")),
):
    message = _validate_template_payload(payload)
    if message:
        return error_response("INVALID_ARGUMENT", message, 422)
    updates: list[str] = []
    params: list[object] = []
    for field in (
        "name", "domain", "question_count", "duration_minutes", "difficulty",
        "followup_layers", "opening_text", "closing_text",
    ):
        value = getattr(payload, field)
        if value is None:
            continue
        updates.append(f"{field} = ?")
        params.append(value.strip() if field == "name" and isinstance(value, str) else value)
    if payload.dimension_weights is not None:
        updates.append("dimension_weights_json = ?")
        params.append(dumps(payload.dimension_weights))
    if not updates:
        return error_response("INVALID_ARGUMENT", "至少提供一个待更新字段", 422)
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM interview_templates WHERE id = ?", (template_id,)
        ).fetchone()
        if row is None:
            return error_response("NOT_FOUND", "模板不存在", 404)
        _snapshot_template(conn, row, admin["id"], "编辑前快照")
        updates.extend(["version = version + 1", "updated_at = ?"])
        params.extend([_now(), template_id])
        conn.execute(
            f"UPDATE interview_templates SET {', '.join(updates)} WHERE id = ?", params
        )
        row = conn.execute(
            "SELECT * FROM interview_templates WHERE id = ?", (template_id,)
        ).fetchone()
    write_audit(admin["id"], "template_update", "template", template_id, {
        "fields": [u.split(" = ")[0] for u in updates[:-2]],
    })
    return _template_dict(row)


@router.post("/templates/{template_id}/publish")
def admin_publish_template(
    template_id: int,
    admin: dict = Depends(require_permission("templates")),
):
    """发布模板：同一 domain 只保留一条 published，其余自动下架。"""
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM interview_templates WHERE id = ?", (template_id,)
        ).fetchone()
        if row is None:
            return error_response("NOT_FOUND", "模板不存在", 404)
        _snapshot_template(conn, row, admin["id"], "发布前快照")
        offline_ids = [
            item[0]
            for item in conn.execute(
                "SELECT id FROM interview_templates WHERE domain = ? "
                "AND status = 'published' AND id != ?",
                (row["domain"], template_id),
            ).fetchall()
        ]
        if offline_ids:
            placeholders = ",".join("?" for _ in offline_ids)
            conn.execute(
                f"UPDATE interview_templates SET status = 'offline', updated_at = ? "
                f"WHERE id IN ({placeholders})",
                [_now(), *offline_ids],
            )
        conn.execute(
            "UPDATE interview_templates SET status = 'published', updated_at = ? "
            "WHERE id = ?",
            (_now(), template_id),
        )
        row = conn.execute(
            "SELECT * FROM interview_templates WHERE id = ?", (template_id,)
        ).fetchone()
    write_audit(admin["id"], "template_publish", "template", template_id, {
        "domain": row["domain"],
        "offlined_ids": offline_ids,
    })
    return {**_template_dict(row), "offlined_ids": offline_ids}


@router.post("/templates/{template_id}/offline")
def admin_offline_template(
    template_id: int,
    admin: dict = Depends(require_permission("templates")),
):
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM interview_templates WHERE id = ?", (template_id,)
        ).fetchone()
        if row is None:
            return error_response("NOT_FOUND", "模板不存在", 404)
        _snapshot_template(conn, row, admin["id"], "下架前快照")
        conn.execute(
            "UPDATE interview_templates SET status = 'offline', updated_at = ? "
            "WHERE id = ?",
            (_now(), template_id),
        )
        row = conn.execute(
            "SELECT * FROM interview_templates WHERE id = ?", (template_id,)
        ).fetchone()
    write_audit(admin["id"], "template_offline", "template", template_id, {})
    return _template_dict(row)


@router.delete("/templates/{template_id}")
def admin_delete_template(
    template_id: int,
    admin: dict = Depends(require_permission("templates", "delete")),
):
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM interview_templates WHERE id = ?", (template_id,)
        ).fetchone()
        if row is None:
            return error_response("NOT_FOUND", "模板不存在", 404)
        conn.execute(
            "DELETE FROM interview_templates WHERE id = ?", (template_id,)
        )
    write_audit(admin["id"], "template_delete", "template", template_id, {
        "name": row["name"],
    })
    return {"id": template_id, "deleted": True}


class TemplatePreviewRequest(BaseModel):
    jd_text: str = ""
    job_title: str = ""


@router.post("/templates/{template_id}/preview")
def admin_preview_template(
    template_id: int,
    payload: TemplatePreviewRequest | None = None,
    _admin: dict = Depends(require_permission("templates")),
):
    """模板试跑：按模板配置从题库抽题生成蓝图草稿，不写任何表。"""
    body = payload or TemplatePreviewRequest()
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM interview_templates WHERE id = ?", (template_id,)
        ).fetchone()
        if row is None:
            return error_response("NOT_FOUND", "模板不存在", 404)
        template = _template_dict(row)
        wanted = max(int(template["question_count"] or 0), 0)
        difficulty = template["difficulty"] or "adaptive"
        domain = template["domain"] or "it"
        picked: list = []
        if wanted and difficulty in DIFFICULTIES:
            picked = conn.execute(
                "SELECT * FROM question_bank_items WHERE domain = ? "
                "AND status IN ('approved', 'published') AND difficulty = ? "
                "ORDER BY RANDOM() LIMIT ?",
                (domain, difficulty, wanted),
            ).fetchall()
        if len(picked) < wanted:
            seen = [item["id"] for item in picked]
            exclude = f"AND id NOT IN ({','.join('?' for _ in seen)})" if seen else ""
            picked.extend(
                conn.execute(
                    "SELECT * FROM question_bank_items WHERE domain = ? "
                    f"AND status IN ('approved', 'published') {exclude} "
                    "ORDER BY RANDOM() LIMIT ?",
                    (domain, *seen, wanted - len(picked)),
                ).fetchall()
            )
    questions: list[dict] = []
    for idx in range(wanted):
        if idx < len(picked):
            item = picked[idx]
            questions.append({
                "idx": idx + 1,
                "text": item["text"],
                "category": item["type"] or "",
                "difficulty": item["difficulty"],
                "source": "bank",
            })
        else:
            questions.append({
                "idx": idx + 1,
                "text": "（AI 生成题占位）根据岗位 JD 自动生成",
                "category": "",
                "difficulty": difficulty,
                "source": "generated_placeholder",
            })
    return {
        "template_id": template["id"],
        "template_name": template["name"],
        "job_title": body.job_title,
        "jd_text": body.jd_text,
        "question_count": template["question_count"],
        "duration_minutes": template["duration_minutes"],
        "difficulty": template["difficulty"],
        "followup_layers": template["followup_layers"],
        "opening_text": template["opening_text"],
        "closing_text": template["closing_text"],
        "questions": questions,
        "preview": True,
    }


# ============================== 模板版本与回滚 ==============================


class RollbackRequest(BaseModel):
    version: int = Field(ge=1)
    change_note: str = Field(default="", max_length=500)


@router.get("/templates/{template_id}/versions")
def admin_list_template_versions(
    template_id: int,
    _admin: dict = Depends(require_permission_view("templates")),
):
    with db_session() as conn:
        template = conn.execute(
            "SELECT id FROM interview_templates WHERE id = ?", (template_id,)
        ).fetchone()
        if template is None:
            return error_response("NOT_FOUND", "模板不存在", 404)
        rows = conn.execute(
            "SELECT * FROM interview_template_versions WHERE template_id = ? "
            "ORDER BY version DESC",
            (template_id,),
        ).fetchall()
    return [_template_version_dict(r) for r in rows]


@router.post("/templates/{template_id}/rollback")
def admin_rollback_template(
    template_id: int,
    payload: RollbackRequest,
    admin: dict = Depends(require_permission("templates")),
):
    """将模板回滚到指定历史版本，并自动写入当前状态为新的历史快照。"""
    with db_session() as conn:
        current = conn.execute(
            "SELECT * FROM interview_templates WHERE id = ?", (template_id,)
        ).fetchone()
        if current is None:
            return error_response("NOT_FOUND", "模板不存在", 404)
        target = conn.execute(
            "SELECT * FROM interview_template_versions WHERE template_id = ? AND version = ?",
            (template_id, payload.version),
        ).fetchone()
        if target is None:
            return error_response("NOT_FOUND", "目标版本不存在", 404)
        if target["version"] == current["version"]:
            return error_response("INVALID_ARGUMENT", "当前已是目标版本", 422)
        _snapshot_template(conn, current, admin["id"], f"回滚至 v{payload.version} 前快照")
        conn.execute(
            "UPDATE interview_templates SET "
            "name = ?, domain = ?, question_count = ?, duration_minutes = ?, "
            "difficulty = ?, followup_layers = ?, dimension_weights_json = ?, "
            "opening_text = ?, closing_text = ?, status = ?, "
            "version = version + 1, updated_at = ? WHERE id = ?",
            (
                target["name"],
                target["domain"],
                target["question_count"],
                target["duration_minutes"],
                target["difficulty"],
                target["followup_layers"],
                target["dimension_weights_json"],
                target["opening_text"],
                target["closing_text"],
                target["status"],
                _now(),
                template_id,
            ),
        )
        new_row = conn.execute(
            "SELECT * FROM interview_templates WHERE id = ?", (template_id,)
        ).fetchone()
    write_audit(admin["id"], "template_rollback", "template", template_id, {
        "from_version": current["version"],
        "to_version": payload.version,
        "new_version": new_row["version"],
        "change_note": payload.change_note,
    })
    return _template_dict(new_row)


# ============================== 评分规则 ==============================


@router.get("/scoring")
def admin_list_scoring(_admin: dict = Depends(require_permission_view("scoring"))):
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM scoring_rules ORDER BY is_active DESC, id DESC"
        ).fetchall()
    return [_scoring_dict(row) for row in rows]


@router.post("/scoring", status_code=201)
def admin_create_scoring(
    payload: ScoringCreate,
    admin: dict = Depends(require_permission("scoring")),
):
    if not _weights_valid(payload.dimension_weights):
        return error_response(
            "WEIGHTS_NOT_100", "六维权重之和必须为 100（允许 ±0.5 误差）", 422
        )
    with db_session() as conn:
        cursor = conn.execute(
            "INSERT INTO scoring_rules (name, dimension_weights_json, "
            "grade_ranges_json, report_modules_json, is_active, version, created_at) "
            "VALUES (?, ?, ?, ?, 0, 1, ?)",
            (
                payload.name.strip(),
                dumps(payload.dimension_weights),
                dumps(payload.grade_ranges),
                dumps(payload.report_modules),
                _now(),
            ),
        )
        row = conn.execute(
            "SELECT * FROM scoring_rules WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()
    write_audit(admin["id"], "scoring_create", "scoring_rule", row["id"], {
        "name": row["name"],
    })
    return _scoring_dict(row)


@router.put("/scoring/{rule_id}")
def admin_update_scoring(
    rule_id: int,
    payload: ScoringUpdate,
    admin: dict = Depends(require_permission("scoring")),
):
    if payload.dimension_weights is not None and not _weights_valid(
        payload.dimension_weights
    ):
        return error_response(
            "WEIGHTS_NOT_100", "六维权重之和必须为 100（允许 ±0.5 误差）", 422
        )
    updates: list[str] = []
    params: list[object] = []
    if payload.name is not None:
        updates.append("name = ?")
        params.append(payload.name.strip())
    if payload.dimension_weights is not None:
        updates.append("dimension_weights_json = ?")
        params.append(dumps(payload.dimension_weights))
    if payload.grade_ranges is not None:
        updates.append("grade_ranges_json = ?")
        params.append(dumps(payload.grade_ranges))
    if payload.report_modules is not None:
        updates.append("report_modules_json = ?")
        params.append(dumps(payload.report_modules))
    if not updates:
        return error_response("INVALID_ARGUMENT", "至少提供一个待更新字段", 422)
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM scoring_rules WHERE id = ?", (rule_id,)
        ).fetchone()
        if row is None:
            return error_response("NOT_FOUND", "评分规则不存在", 404)
        updates.append("version = version + 1")
        params.append(rule_id)
        conn.execute(
            f"UPDATE scoring_rules SET {', '.join(updates)} WHERE id = ?", params
        )
        row = conn.execute(
            "SELECT * FROM scoring_rules WHERE id = ?", (rule_id,)
        ).fetchone()
    write_audit(admin["id"], "scoring_update", "scoring_rule", rule_id, {
        "name": row["name"], "version": row["version"],
    })
    return _scoring_dict(row)


@router.post("/scoring/{rule_id}/activate")
def admin_activate_scoring(
    rule_id: int,
    admin: dict = Depends(require_permission("scoring")),
):
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM scoring_rules WHERE id = ?", (rule_id,)
        ).fetchone()
        if row is None:
            return error_response("NOT_FOUND", "评分规则不存在", 404)
        conn.execute("UPDATE scoring_rules SET is_active = 0")
        conn.execute("UPDATE scoring_rules SET is_active = 1 WHERE id = ?", (rule_id,))
        row = conn.execute(
            "SELECT * FROM scoring_rules WHERE id = ?", (rule_id,)
        ).fetchone()
    write_audit(admin["id"], "scoring_activate", "scoring_rule", rule_id, {
        "name": row["name"],
    })
    return _scoring_dict(row)


# ============================== 敏感词 ==============================


@router.get("/sensitive-words")
def admin_list_sensitive_words(
    q: str = Query(""),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    _admin: dict = Depends(require_permission_view("moderation")),
):
    where = "WHERE word LIKE ?" if q.strip() else ""
    params: list[object] = [f"%{q.strip()}%"] if q.strip() else []
    offset = (page - 1) * page_size
    with db_session() as conn:
        total = conn.execute(
            f"SELECT COUNT(*) FROM sensitive_words {where}", params
        ).fetchone()[0]
        rows = conn.execute(
            f"SELECT * FROM sensitive_words {where} ORDER BY id DESC LIMIT ? OFFSET ?",
            [*params, page_size, offset],
        ).fetchall()
    items = [
        {
            "id": row["id"],
            "word": row["word"],
            "action": row["action"],
            "created_at": row["created_at"],
        }
        for row in rows
    ]
    return _paged(items, int(total), page, page_size)


@router.post("/sensitive-words", status_code=201)
def admin_create_sensitive_word(
    payload: SensitiveWordCreate,
    admin: dict = Depends(require_permission("moderation")),
):
    word = payload.word.strip()
    if not word:
        return error_response("INVALID_ARGUMENT", "敏感词不能为空", 422)
    if payload.action not in ("block", "mask"):
        return error_response(
            "INVALID_ARGUMENT", "处置方式仅支持 block / mask", 422
        )
    with db_session() as conn:
        existing = conn.execute(
            "SELECT 1 FROM sensitive_words WHERE word = ?", (word,)
        ).fetchone()
        if existing is not None:
            return error_response("DUPLICATE_WORD", "该敏感词已存在", 409)
        cursor = conn.execute(
            "INSERT INTO sensitive_words (word, action, created_at) VALUES (?, ?, ?)",
            (word, payload.action, _now()),
        )
        word_id = int(cursor.lastrowid)
    write_audit(admin["id"], "sensitive_word_create", "sensitive_word", word_id, {
        "word": word,
        "action": payload.action,
    })
    return {"id": word_id, "word": word, "action": payload.action}


@router.delete("/sensitive-words/{word_id}")
def admin_delete_sensitive_word(
    word_id: int,
    admin: dict = Depends(require_permission("moderation", "delete")),
):
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM sensitive_words WHERE id = ?", (word_id,)
        ).fetchone()
        if row is None:
            return error_response("NOT_FOUND", "敏感词不存在", 404)
        conn.execute("DELETE FROM sensitive_words WHERE id = ?", (word_id,))
    write_audit(admin["id"], "sensitive_word_delete", "sensitive_word", word_id, {
        "word": row["word"],
    })
    return {"id": word_id, "deleted": True}


# ============================== 内容审核队列 ==============================


class ModerationReviewRequest(BaseModel):
    action: str
    note: str = ""


@router.get("/moderation/queue")
def admin_moderation_queue(
    kind: str = Query("all"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    _admin: dict = Depends(require_permission_view("moderation")),
):
    """待审队列：待审题库题目 + 命中敏感词的近期报告文本。"""
    if kind not in ("all", "question", "report"):
        return error_response("INVALID_ARGUMENT", "kind 仅支持 all / question / report", 422)
    items: list[dict] = []
    with db_session() as conn:
        if kind in ("all", "question"):
            rows = conn.execute(
                "SELECT * FROM question_bank_items WHERE status = 'pending' "
                "ORDER BY id DESC"
            ).fetchall()
            for row in rows:
                text = row["text"] or ""
                items.append({
                    "kind": "question",
                    "id": row["id"],
                    "ref_id": row["id"],
                    "title": text[:30],
                    "excerpt": text[:120],
                    "hit_words": [],
                    "status": row["status"],
                    "created_at": row["created_at"],
                })
        if kind in ("all", "report"):
            rows = conn.execute(
                "SELECT * FROM moderation_items WHERE kind = 'report' "
                "AND status = 'pending' ORDER BY id DESC"
            ).fetchall()
            for row in rows:
                items.append({
                    "kind": "report",
                    "id": row["item_id"],
                    "ref_id": row["ref_id"],
                    "title": row["title"],
                    "excerpt": row["excerpt"],
                    "hit_words": loads(row["hit_words"], []) or [],
                    "status": "pending",
                    "created_at": row["created_at"],
                })
    total = len(items)
    start = (page - 1) * page_size
    return _paged(items[start:start + page_size], total, page, page_size)


@router.post("/moderation/{kind}/{item_id}/review")
def admin_moderation_review(
    kind: str,
    item_id: int,
    payload: ModerationReviewRequest,
    admin: dict = Depends(require_permission("moderation")),
):
    """审核处置：题目通过发布/移除；报告在 extra_json 标记审核结果。"""
    if kind not in ("question", "report"):
        return error_response("INVALID_ARGUMENT", "kind 仅支持 question / report", 422)
    if payload.action not in ("approve", "remove"):
        return error_response("INVALID_ARGUMENT", "action 仅支持 approve / remove", 422)
    with db_session() as conn:
        if kind == "question":
            row = conn.execute(
                "SELECT * FROM question_bank_items WHERE id = ?", (item_id,)
            ).fetchone()
            if row is None:
                return error_response("NOT_FOUND", "题目不存在", 404)
            new_status = "published" if payload.action == "approve" else "removed"
            conn.execute(
                "UPDATE question_bank_items SET status = ?, updated_at = ? WHERE id = ?",
                (new_status, _now(), item_id),
            )
        else:
            row = conn.execute(
                "SELECT * FROM reports WHERE id = ?", (item_id,)
            ).fetchone()
            if row is None:
                return error_response("NOT_FOUND", "报告不存在", 404)
            extra = loads(row["extra_json"], {}) or {}
            if payload.action == "approve":
                extra["moderation_reviewed"] = True
            else:
                extra["moderation_removed"] = True
            if payload.note:
                extra["moderation_note"] = payload.note
            conn.execute(
                "UPDATE reports SET extra_json = ? WHERE id = ?",
                (dumps(extra), item_id),
            )
            # 队列项同步出队并记录处置结果，避免已审报告反复出现在待审列表。
            conn.execute(
                "UPDATE moderation_items SET status = ?, reviewed_at = ?, "
                "reviewer_id = ? WHERE kind = 'report' AND item_id = ?",
                (
                    "approved" if payload.action == "approve" else "removed",
                    _now(),
                    admin["id"],
                    item_id,
                ),
            )
    write_audit(admin["id"], "moderation_review", kind, item_id, {
        "action": payload.action,
        "note": payload.note,
    })
    return {"id": item_id, "kind": kind, "action": payload.action, "reviewed": True}


# ============================== 反馈 ==============================


def _feedback_dict(row) -> dict:
    keys = row.keys()
    return {
        "id": row["id"],
        "user_id": row["user_id"],
        "username": row["username"] if "username" in keys else None,
        "nickname": row["nickname"] if "nickname" in keys else None,
        "category": row["category"],
        "content": row["content"],
        "contact": row["contact"],
        "status": row["status"],
        "admin_reply": row["admin_reply"],
        # 老库未迁移时该列可能不存在，按未授权处理，避免整页报错。
        "show_on_wall": row["show_on_wall"] if "show_on_wall" in keys else 0,
        "created_at": row["created_at"],
        "replied_at": row["replied_at"],
    }


@router.get("/feedback")
def admin_list_feedback(
    status: str = Query(""),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    _admin: dict = Depends(require_permission_view("feedback")),
):
    if status and status not in ("pending", "resolved"):
        return error_response("INVALID_ARGUMENT", "反馈状态不合法", 422)
    where = "" if not status else "WHERE f.status = ?"
    params: list[object] = [status] if status else []
    offset = (page - 1) * page_size
    with db_session() as conn:
        total = conn.execute(
            f"SELECT COUNT(*) FROM feedback f {where}", params
        ).fetchone()[0]
        rows = conn.execute(
            "SELECT f.*, u.username, u.nickname FROM feedback f "
            "LEFT JOIN users u ON u.id = f.user_id "
            f"{where} ORDER BY f.id DESC LIMIT ? OFFSET ?",
            [*params, page_size, offset],
        ).fetchall()
    return _paged(
        [_feedback_dict(row) for row in rows], int(total), page, page_size
    )


@router.patch("/feedback/{feedback_id}")
def admin_update_feedback(
    feedback_id: int,
    payload: FeedbackUpdate,
    _admin: dict = Depends(require_permission("feedback")),
):
    if payload.status is not None and payload.status not in ("pending", "resolved"):
        return error_response("INVALID_ARGUMENT", "反馈状态不合法", 422)
    if payload.show_on_wall is not None and payload.show_on_wall not in (0, 1):
        return error_response("INVALID_ARGUMENT", "show_on_wall 仅支持 0 或 1", 422)
    updates: list[str] = []
    params: list[object] = []
    if payload.status is not None:
        updates.append("status = ?")
        params.append(payload.status)
    if payload.admin_reply is not None:
        updates.append("admin_reply = ?")
        params.append(payload.admin_reply)
    if payload.show_on_wall is not None:
        updates.append("show_on_wall = ?")
        params.append(int(payload.show_on_wall))
    if not updates:
        return error_response("INVALID_ARGUMENT", "至少提供一个待更新字段", 422)
    if payload.status == "resolved" or payload.admin_reply is not None:
        updates.append("replied_at = ?")
        params.append(_now())
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM feedback WHERE id = ?", (feedback_id,)
        ).fetchone()
        if row is None:
            return error_response("NOT_FOUND", "反馈不存在", 404)
        params.append(feedback_id)
        conn.execute(
            f"UPDATE feedback SET {', '.join(updates)} WHERE id = ?", params
        )
        row = conn.execute(
            "SELECT f.*, u.username, u.nickname FROM feedback f "
            "LEFT JOIN users u ON u.id = f.user_id WHERE f.id = ?",
            (feedback_id,),
        ).fetchone()
    return _feedback_dict(row)


# ============================== 审计日志 ==============================


@router.get("/audit-logs")
def admin_audit_logs(
    action: str = Query(""),
    target_type: str = Query(""),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    _admin: dict = Depends(require_permission_view("ops")),
):
    where: list[str] = []
    params: list[object] = []
    if action:
        where.append("a.action LIKE ?")
        params.append(f"%{action}%")
    if target_type:
        where.append("a.target_type = ?")
        params.append(target_type)
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    offset = (page - 1) * page_size
    with db_session() as conn:
        total = conn.execute(
            f"SELECT COUNT(*) FROM audit_logs a {clause}", params
        ).fetchone()[0]
        rows = conn.execute(
            "SELECT a.*, u.username, u.nickname FROM audit_logs a "
            "LEFT JOIN users u ON u.id = a.user_id "
            f"{clause} ORDER BY a.id DESC LIMIT ? OFFSET ?",
            [*params, page_size, offset],
        ).fetchall()
    items = []
    for row in rows:
        keys = row.keys()
        items.append({
            "id": row["id"],
            "user_id": row["user_id"],
            "username": row["username"] if "username" in keys else None,
            "nickname": row["nickname"] if "nickname" in keys else None,
            "action": row["action"],
            "target_type": row["target_type"],
            "target_id": row["target_id"],
            "detail": loads(row["detail_json"], {}) or {},
            "created_at": row["created_at"],
        })
    return _paged(items, int(total), page, page_size)


# ============================== 漏斗 ==============================


def _event_identity(user_id, props: dict, anon_to_user: dict[str, int] | None = None) -> str | None:
    """漏斗去重身份：登录用户按 user_id，匿名访客优先映射到已登录的同一人。

    登录后事件仍带 anon_id，窗口内先建立 anon_id→user_id 映射，
    这样同一个人登录前的事件与登录后的事件会合并成一条人数记录。
    """
    if user_id is not None:
        return f"u:{user_id}"
    anon_id = props.get("anon_id") if isinstance(props, dict) else None
    if isinstance(anon_id, str) and anon_id:
        mapped = (anon_to_user or {}).get(anon_id)
        if mapped is not None:
            return f"u:{mapped}"
        return f"a:{anon_id}"
    return None


def _funnel_result(steps: list[tuple[str, str]], days: int) -> list[dict]:
    """按事件名统计窗口内人数与次数，主转化率以 home_view 去重人数为分母。"""
    cutoff = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
    names = [name for name, _label in steps]
    placeholders = ",".join("?" for _ in names)
    with db_session() as conn:
        rows = conn.execute(
            "SELECT user_id, name, props_json FROM analytics_events "
            f"WHERE created_at >= ? AND name IN ({placeholders})",
            (cutoff, *names),
        ).fetchall()

    # 先建立匿名标识到登录用户的映射，再统一计数。
    anon_to_user: dict[str, int] = {}
    parsed: list[tuple[str, dict]] = []
    for row in rows:
        props = loads(row["props_json"], {}) or {}
        anon_id = props.get("anon_id") if isinstance(props, dict) else None
        if row["user_id"] is not None and isinstance(anon_id, str) and anon_id:
            anon_to_user[anon_id] = row["user_id"]
        parsed.append((row["name"], props, row["user_id"]))

    event_counts = {name: 0 for name in names}
    user_sets: dict[str, set[str]] = {name: set() for name in names}
    for name, props, user_id in parsed:
        if name not in event_counts:
            continue
        event_counts[name] += 1
        identity = _event_identity(user_id, props, anon_to_user)
        if identity:
            user_sets[name].add(identity)

    first_users = len(user_sets.get("home_view", ()))
    first_events = event_counts.get("home_view", 0)
    result = []
    for name, label in steps:
        user_count = len(user_sets.get(name, ()))
        event_count = event_counts.get(name, 0)
        user_rate = round(user_count / first_users * 100, 2) if first_users else 0.0
        event_rate = round(event_count / first_events * 100, 2) if first_events else 0.0
        result.append(
            {
                "step": name,
                "label": label,
                "count": event_count,
                "event_count": event_count,
                "user_count": user_count,
                "rate": user_rate,
                "event_rate": event_rate,
            }
        )
    return result


@router.get("/funnel")
def admin_funnel(
    days: int = Query(7, ge=1, le=365),
    _admin: dict = Depends(require_permission_view("funnel")),
):
    return _funnel_result(FUNNEL_STEPS, days)


@router.get("/funnel/experience")
def admin_experience_funnel(
    days: int = Query(7, ge=1, le=365),
    _admin: dict = Depends(require_permission_view("funnel")),
):
    """3 分钟极速体验漏斗：与总漏斗同构，便于前端复用同一套渲染。"""
    return _funnel_result(EXPERIENCE_FUNNEL, days)


# ============================== 健康 ==============================


def _avg_answer_latency(conn, cutoff: str) -> float | None:
    rows = conn.execute(
        "SELECT props_json FROM analytics_events WHERE created_at >= ? "
        "AND props_json LIKE '%latency_ms%'",
        (cutoff,),
    ).fetchall()
    values: list[float] = []
    for row in rows:
        props = loads(row["props_json"], {}) or {}
        value = props.get("latency_ms")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        values.append(float(value))
    if not values:
        return None
    return round(sum(values) / len(values), 2)


@router.get("/health")
def admin_health(_admin: dict = Depends(require_permission_view("ops"))):
    now = datetime.now()
    cutoff = (now - timedelta(hours=24)).isoformat(timespec="seconds")
    with db_session() as conn:
        interviews_24h = int(
            conn.execute(
                "SELECT COUNT(*) FROM interviews WHERE created_at >= ?", (cutoff,)
            ).fetchone()[0]
        )
        reports_24h = int(
            conn.execute(
                "SELECT COUNT(*) FROM reports WHERE created_at >= ?", (cutoff,)
            ).fetchone()[0]
        )
        active_users_24h = int(
            conn.execute(
                "SELECT COUNT(DISTINCT user_id) FROM analytics_events "
                "WHERE created_at >= ? AND user_id IS NOT NULL",
                (cutoff,),
            ).fetchone()[0]
        )
        avg_latency = _avg_answer_latency(conn, cutoff)
        db_size = int(
            conn.execute(
                "SELECT COALESCE(SUM(DATA_LENGTH + INDEX_LENGTH), 0) "
                "FROM information_schema.TABLES WHERE TABLE_SCHEMA = DATABASE()"
            ).fetchone()[0]
            or 0
        )
    return {
        "uptime_seconds": metrics.uptime_seconds(),
        "interviews_24h": interviews_24h,
        "reports_24h": reports_24h,
        "errors_24h": metrics.error_count_24h(),
        "avg_answer_latency_ms": avg_latency,
        "db_size_bytes": int(db_size),
        "active_users_24h": active_users_24h,
    }


# ============================== 备份 ==============================


@router.post("/backup")
def admin_backup(_admin: dict = Depends(require_permission("ops"))):
    path = retention.backup_db()
    stat = path.stat()
    return {
        "file": path.name,
        "size": stat.st_size,
        "created_at": datetime.fromtimestamp(stat.st_mtime).isoformat(
            timespec="seconds"
        ),
    }


@router.get("/backups")
def admin_list_backups(_admin: dict = Depends(require_permission_view("ops"))):
    files = []
    if retention.BACKUP_DIR.exists():
        for path in retention.BACKUP_DIR.glob("app-*.sql"):
            stat = path.stat()
            files.append({
                "file": path.name,
                "size": stat.st_size,
                "created_at": datetime.fromtimestamp(stat.st_mtime).isoformat(
                    timespec="seconds"
                ),
                "_mtime": stat.st_mtime,
            })
    files.sort(key=lambda item: item["_mtime"], reverse=True)
    for item in files:
        item.pop("_mtime", None)
    return files


# ============================== 能力维度 ==============================


class DimensionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    description: str = ""
    scoring_standard: str = ""
    weight_min: float = 0
    weight_max: float = 100


class DimensionUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    scoring_standard: str | None = None
    weight_min: float | None = None
    weight_max: float | None = None
    status: str | None = None


def _dimension_dict(row) -> dict:
    return {
        "id": row["id"],
        "name": row["name"],
        "description": row["description"],
        "scoring_standard": row["scoring_standard"],
        "weight_min": row["weight_min"],
        "weight_max": row["weight_max"],
        "status": row["status"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


@router.get("/dimensions")
def admin_list_dimensions(
    status: str = Query(""),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    _admin: dict = Depends(require_permission_view("dimensions")),
):
    if status and status not in ("active", "disabled"):
        return error_response("INVALID_ARGUMENT", "状态仅支持 active / disabled", 422)
    where = "" if not status else "WHERE status = ?"
    params: list[object] = [status] if status else []
    offset = (page - 1) * page_size
    with db_session() as conn:
        total = conn.execute(
            f"SELECT COUNT(*) FROM capability_dimensions {where}", params
        ).fetchone()[0]
        rows = conn.execute(
            f"SELECT * FROM capability_dimensions {where} "
            "ORDER BY id ASC LIMIT ? OFFSET ?",
            [*params, page_size, offset],
        ).fetchall()
    return _paged([_dimension_dict(row) for row in rows], int(total), page, page_size)


@router.post("/dimensions", status_code=201)
def admin_create_dimension(
    payload: DimensionCreate,
    admin: dict = Depends(require_permission("dimensions")),
):
    name = payload.name.strip()
    if not name:
        return error_response("INVALID_ARGUMENT", "维度名称不能为空", 422)
    now = _now()
    with db_session() as conn:
        existing = conn.execute(
            "SELECT 1 FROM capability_dimensions WHERE name = ?", (name,)
        ).fetchone()
        if existing is not None:
            return error_response("DUPLICATE_DIMENSION", "维度名称已存在", 409)
        cursor = conn.execute(
            "INSERT INTO capability_dimensions (name, description, scoring_standard, "
            "weight_min, weight_max, status, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, 'active', ?, ?)",
            (
                name,
                payload.description,
                payload.scoring_standard,
                payload.weight_min,
                payload.weight_max,
                now,
                now,
            ),
        )
        dimension_id = int(cursor.lastrowid)
        row = conn.execute(
            "SELECT * FROM capability_dimensions WHERE id = ?", (dimension_id,)
        ).fetchone()
    write_audit(admin["id"], "dimension_create", "dimension", dimension_id, {
        "name": name,
    })
    return _dimension_dict(row)


@router.put("/dimensions/{dimension_id}")
def admin_update_dimension(
    dimension_id: int,
    payload: DimensionUpdate,
    admin: dict = Depends(require_permission("dimensions")),
):
    updates: list[str] = []
    params: list[object] = []
    if payload.name is not None:
        name = payload.name.strip()
        if not name:
            return error_response("INVALID_ARGUMENT", "维度名称不能为空", 422)
        updates.append("name = ?")
        params.append(name)
    for field in ("description", "scoring_standard", "weight_min", "weight_max"):
        value = getattr(payload, field)
        if value is None:
            continue
        updates.append(f"{field} = ?")
        params.append(value)
    if payload.status is not None:
        if payload.status not in ("active", "disabled"):
            return error_response(
                "INVALID_ARGUMENT", "状态仅支持 active / disabled", 422
            )
        updates.append("status = ?")
        params.append(payload.status)
    if not updates:
        return error_response("INVALID_ARGUMENT", "至少提供一个待更新字段", 422)
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM capability_dimensions WHERE id = ?", (dimension_id,)
        ).fetchone()
        if row is None:
            return error_response("NOT_FOUND", "能力维度不存在", 404)
        if payload.name is not None:
            conflict = conn.execute(
                "SELECT 1 FROM capability_dimensions WHERE name = ? AND id != ?",
                (payload.name.strip(), dimension_id),
            ).fetchone()
            if conflict is not None:
                return error_response("DUPLICATE_DIMENSION", "维度名称已存在", 409)
        updates.append("updated_at = ?")
        params.extend([_now(), dimension_id])
        conn.execute(
            f"UPDATE capability_dimensions SET {', '.join(updates)} WHERE id = ?",
            params,
        )
        row = conn.execute(
            "SELECT * FROM capability_dimensions WHERE id = ?", (dimension_id,)
        ).fetchone()
    write_audit(admin["id"], "dimension_update", "dimension", dimension_id, {
        "fields": [item.split(" = ")[0] for item in updates[:-1]],
    })
    return _dimension_dict(row)


def _dimension_in_use(conn, dimension_id: int, name: str) -> bool:
    """维度被能力模型 items 或评分规则权重引用时不可删除。"""
    for row in conn.execute("SELECT items_json FROM capability_models").fetchall():
        items = loads(row["items_json"], []) or []
        if any(item.get("dimension_id") == dimension_id for item in items):
            return True
    referenced = conn.execute(
        "SELECT 1 FROM scoring_rules WHERE dimension_weights_json LIKE ? LIMIT 1",
        (f'%"{name}"%',),
    ).fetchone()
    return referenced is not None


@router.delete("/dimensions/{dimension_id}")
def admin_delete_dimension(
    dimension_id: int,
    admin: dict = Depends(require_permission("dimensions", "delete")),
):
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM capability_dimensions WHERE id = ?", (dimension_id,)
        ).fetchone()
        if row is None:
            return error_response("NOT_FOUND", "能力维度不存在", 404)
        if _dimension_in_use(conn, dimension_id, row["name"]):
            return error_response(
                "DIMENSION_IN_USE", "维度已被能力模型或评分规则引用，无法删除", 409
            )
        conn.execute(
            "DELETE FROM capability_dimensions WHERE id = ?", (dimension_id,)
        )
    write_audit(admin["id"], "dimension_delete", "dimension", dimension_id, {
        "name": row["name"],
    })
    return {"id": dimension_id, "deleted": True}


# ============================== 能力模型 ==============================


class CapabilityModelItem(BaseModel):
    dimension_id: int
    name: str = ""
    weight: float = 0
    target_level: str = ""


class CapabilityModelCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    job_family: str = Field(min_length=1, max_length=50)
    items: list[CapabilityModelItem] = Field(default_factory=list)


class CapabilityModelUpdate(BaseModel):
    name: str | None = None
    job_family: str | None = None
    items: list[CapabilityModelItem] | None = None


def _capability_model_dict(row) -> dict:
    return {
        "id": row["id"],
        "name": row["name"],
        "job_family": row["job_family"],
        "items": loads(row["items_json"], []) or [],
        "version": row["version"],
        "status": row["status"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _items_weights_valid(items: list[CapabilityModelItem]) -> bool:
    if not items:
        return False
    total = sum(float(item.weight) for item in items if item.weight >= 0)
    if any(item.weight < 0 for item in items):
        return False
    return abs(total - 100) <= 0.5


@router.get("/capability-models")
def admin_list_capability_models(
    job_family: str = Query(""),
    status: str = Query(""),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    _admin: dict = Depends(require_permission_view("capmodels")),
):
    if status and status not in ("draft", "published", "offline"):
        return error_response("INVALID_ARGUMENT", "模型状态不合法", 422)
    where: list[str] = []
    params: list[object] = []
    if job_family:
        where.append("job_family = ?")
        params.append(job_family)
    if status:
        where.append("status = ?")
        params.append(status)
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    offset = (page - 1) * page_size
    with db_session() as conn:
        total = conn.execute(
            f"SELECT COUNT(*) FROM capability_models {clause}", params
        ).fetchone()[0]
        rows = conn.execute(
            f"SELECT * FROM capability_models {clause} "
            "ORDER BY id DESC LIMIT ? OFFSET ?",
            [*params, page_size, offset],
        ).fetchall()
    return _paged(
        [_capability_model_dict(row) for row in rows], int(total), page, page_size
    )


@router.post("/capability-models", status_code=201)
def admin_create_capability_model(
    payload: CapabilityModelCreate,
    admin: dict = Depends(require_permission("capmodels")),
):
    if not _items_weights_valid(payload.items):
        return error_response(
            "WEIGHTS_NOT_100", "模型维度权重之和必须为 100（允许 ±0.5 误差）", 422
        )
    now = _now()
    with db_session() as conn:
        cursor = conn.execute(
            "INSERT INTO capability_models (name, job_family, items_json, version, "
            "status, created_at, updated_at) VALUES (?, ?, ?, 1, 'draft', ?, ?)",
            (
                payload.name.strip(),
                payload.job_family.strip(),
                dumps([item.model_dump() for item in payload.items]),
                now,
                now,
            ),
        )
        model_id = int(cursor.lastrowid)
        row = conn.execute(
            "SELECT * FROM capability_models WHERE id = ?", (model_id,)
        ).fetchone()
    write_audit(admin["id"], "capability_model_create", "capability_model", model_id, {
        "name": payload.name,
        "job_family": payload.job_family,
    })
    return _capability_model_dict(row)


@router.put("/capability-models/{model_id}")
def admin_update_capability_model(
    model_id: int,
    payload: CapabilityModelUpdate,
    admin: dict = Depends(require_permission("capmodels")),
):
    """修改能力模型：版本号 +1（同行更新，历史以 version 字段体现）。"""
    updates: list[str] = []
    params: list[object] = []
    if payload.name is not None:
        name = payload.name.strip()
        if not name:
            return error_response("INVALID_ARGUMENT", "模型名称不能为空", 422)
        updates.append("name = ?")
        params.append(name)
    if payload.job_family is not None:
        job_family = payload.job_family.strip()
        if not job_family:
            return error_response("INVALID_ARGUMENT", "岗位族不能为空", 422)
        updates.append("job_family = ?")
        params.append(job_family)
    if payload.items is not None:
        if not _items_weights_valid(payload.items):
            return error_response(
                "WEIGHTS_NOT_100", "模型维度权重之和必须为 100（允许 ±0.5 误差）", 422
            )
        updates.append("items_json = ?")
        params.append(dumps([item.model_dump() for item in payload.items]))
    if not updates:
        return error_response("INVALID_ARGUMENT", "至少提供一个待更新字段", 422)
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM capability_models WHERE id = ?", (model_id,)
        ).fetchone()
        if row is None:
            return error_response("NOT_FOUND", "能力模型不存在", 404)
        updates.extend(["version = version + 1", "updated_at = ?"])
        params.extend([_now(), model_id])
        conn.execute(
            f"UPDATE capability_models SET {', '.join(updates)} WHERE id = ?", params
        )
        row = conn.execute(
            "SELECT * FROM capability_models WHERE id = ?", (model_id,)
        ).fetchone()
    write_audit(admin["id"], "capability_model_update", "capability_model", model_id, {
        "fields": [item.split(" = ")[0] for item in updates[:-2]],
        "version": row["version"],
    })
    return _capability_model_dict(row)


@router.post("/capability-models/{model_id}/publish")
def admin_publish_capability_model(
    model_id: int,
    admin: dict = Depends(require_permission("capmodels")),
):
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM capability_models WHERE id = ?", (model_id,)
        ).fetchone()
        if row is None:
            return error_response("NOT_FOUND", "能力模型不存在", 404)
        conn.execute(
            "UPDATE capability_models SET status = 'published', updated_at = ? "
            "WHERE id = ?",
            (_now(), model_id),
        )
        row = conn.execute(
            "SELECT * FROM capability_models WHERE id = ?", (model_id,)
        ).fetchone()
    write_audit(
        admin["id"], "capability_model_publish", "capability_model", model_id, {}
    )
    return _capability_model_dict(row)


@router.post("/capability-models/{model_id}/offline")
def admin_offline_capability_model(
    model_id: int,
    admin: dict = Depends(require_permission("capmodels")),
):
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM capability_models WHERE id = ?", (model_id,)
        ).fetchone()
        if row is None:
            return error_response("NOT_FOUND", "能力模型不存在", 404)
        conn.execute(
            "UPDATE capability_models SET status = 'offline', updated_at = ? "
            "WHERE id = ?",
            (_now(), model_id),
        )
        row = conn.execute(
            "SELECT * FROM capability_models WHERE id = ?", (model_id,)
        ).fetchone()
    write_audit(
        admin["id"], "capability_model_offline", "capability_model", model_id, {}
    )
    return _capability_model_dict(row)


@router.delete("/capability-models/{model_id}")
def admin_delete_capability_model(
    model_id: int,
    admin: dict = Depends(require_permission("capmodels", "delete")),
):
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM capability_models WHERE id = ?", (model_id,)
        ).fetchone()
        if row is None:
            return error_response("NOT_FOUND", "能力模型不存在", 404)
        if row["status"] == "published":
            return error_response(
                "MODEL_PUBLISHED", "已发布的模型不能删除，请先下架", 409
            )
        conn.execute("DELETE FROM capability_models WHERE id = ?", (model_id,))
    write_audit(admin["id"], "capability_model_delete", "capability_model", model_id, {
        "name": row["name"],
    })
    return {"id": model_id, "deleted": True}


# ============================== 系统字典 ==============================


class DictCreate(BaseModel):
    dict_type: str = Field(min_length=1, max_length=50)
    dict_key: str = Field(min_length=1, max_length=50)
    label: str = Field(min_length=1, max_length=100)
    value: str = ""
    sort: int = 0


class DictUpdate(BaseModel):
    dict_key: str | None = None
    label: str | None = None
    value: str | None = None
    sort: int | None = None
    status: str | None = None


def _dict_dict(row) -> dict:
    return {
        "id": row["id"],
        "dict_type": row["dict_type"],
        "dict_key": row["dict_key"],
        "label": row["label"],
        "value": row["value"],
        "sort": row["sort"],
        "status": row["status"],
        "created_at": row["created_at"],
    }


@router.get("/dicts")
def admin_list_dicts(
    dict_type: str = Query(""),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    _admin: dict = Depends(require_permission_view("dicts")),
):
    where = "" if not dict_type else "WHERE dict_type = ?"
    params: list[object] = [dict_type] if dict_type else []
    offset = (page - 1) * page_size
    with db_session() as conn:
        total = conn.execute(
            f"SELECT COUNT(*) FROM sys_dicts {where}", params
        ).fetchone()[0]
        rows = conn.execute(
            f"SELECT * FROM sys_dicts {where} "
            "ORDER BY dict_type, sort, id LIMIT ? OFFSET ?",
            [*params, page_size, offset],
        ).fetchall()
    return _paged([_dict_dict(row) for row in rows], int(total), page, page_size)


@router.post("/dicts", status_code=201)
def admin_create_dict(
    payload: DictCreate,
    admin: dict = Depends(require_permission("dicts")),
):
    with db_session() as conn:
        existing = conn.execute(
            "SELECT 1 FROM sys_dicts WHERE dict_type = ? AND dict_key = ?",
            (payload.dict_type.strip(), payload.dict_key.strip()),
        ).fetchone()
        if existing is not None:
            return error_response("DUPLICATE_DICT", "同类型下字典键已存在", 409)
        cursor = conn.execute(
            "INSERT INTO sys_dicts (dict_type, dict_key, label, value, sort, status, "
            "created_at) VALUES (?, ?, ?, ?, ?, 'active', ?)",
            (
                payload.dict_type.strip(),
                payload.dict_key.strip(),
                payload.label.strip(),
                payload.value,
                payload.sort,
                _now(),
            ),
        )
        dict_id = int(cursor.lastrowid)
        row = conn.execute(
            "SELECT * FROM sys_dicts WHERE id = ?", (dict_id,)
        ).fetchone()
    write_audit(admin["id"], "dict_create", "sys_dict", dict_id, {
        "dict_type": payload.dict_type,
        "dict_key": payload.dict_key,
    })
    return _dict_dict(row)


@router.put("/dicts/{dict_id}")
def admin_update_dict(
    dict_id: int,
    payload: DictUpdate,
    admin: dict = Depends(require_permission("dicts")),
):
    updates: list[str] = []
    params: list[object] = []
    for field in ("dict_key", "label", "value", "sort", "status"):
        value = getattr(payload, field)
        if value is None:
            continue
        if field == "status" and value not in ("active", "disabled"):
            return error_response(
                "INVALID_ARGUMENT", "状态仅支持 active / disabled", 422
            )
        updates.append(f"{field} = ?")
        params.append(value.strip() if isinstance(value, str) else value)
    if not updates:
        return error_response("INVALID_ARGUMENT", "至少提供一个待更新字段", 422)
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM sys_dicts WHERE id = ?", (dict_id,)
        ).fetchone()
        if row is None:
            return error_response("NOT_FOUND", "字典项不存在", 404)
        if payload.dict_key is not None:
            conflict = conn.execute(
                "SELECT 1 FROM sys_dicts WHERE dict_type = ? AND dict_key = ? "
                "AND id != ?",
                (row["dict_type"], payload.dict_key.strip(), dict_id),
            ).fetchone()
            if conflict is not None:
                return error_response("DUPLICATE_DICT", "同类型下字典键已存在", 409)
        params.append(dict_id)
        conn.execute(
            f"UPDATE sys_dicts SET {', '.join(updates)} WHERE id = ?", params
        )
        row = conn.execute(
            "SELECT * FROM sys_dicts WHERE id = ?", (dict_id,)
        ).fetchone()
    write_audit(admin["id"], "dict_update", "sys_dict", dict_id, {
        "fields": [item.split(" = ")[0] for item in updates],
    })
    return _dict_dict(row)


@router.delete("/dicts/{dict_id}")
def admin_delete_dict(
    dict_id: int,
    admin: dict = Depends(require_permission("dicts", "delete")),
):
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM sys_dicts WHERE id = ?", (dict_id,)
        ).fetchone()
        if row is None:
            return error_response("NOT_FOUND", "字典项不存在", 404)
        conn.execute("DELETE FROM sys_dicts WHERE id = ?", (dict_id,))
    write_audit(admin["id"], "dict_delete", "sys_dict", dict_id, {
        "dict_type": row["dict_type"],
        "dict_key": row["dict_key"],
    })
    return {"id": dict_id, "deleted": True}


@public_router.get("/api/dicts/{dict_type}")
def public_list_dicts(dict_type: str):
    """公开字典查询：仅返回 active 项的 key/label/value，按 sort 排序。"""
    with db_session() as conn:
        rows = conn.execute(
            "SELECT dict_key, label, value FROM sys_dicts "
            "WHERE dict_type = ? AND status = 'active' ORDER BY sort, id",
            (dict_type,),
        ).fetchall()
    return [
        {"key": row["dict_key"], "label": row["label"], "value": row["value"]}
        for row in rows
    ]


@public_router.get("/api/public/feedback-wall")
def public_feedback_wall():
    """反馈墙：仅返回显式授权（show_on_wall=1）的脱敏反馈。

    字段固定为 category/content/created_at，绝不返回 contact 与 user_id。
    """
    with db_session() as conn:
        rows = conn.execute(
            "SELECT category, content, created_at FROM feedback "
            "WHERE show_on_wall = 1 "
            "ORDER BY created_at DESC LIMIT 100"
        ).fetchall()
    return [
        {
            "category": row["category"],
            "content": row["content"],
            "created_at": row["created_at"],
        }
        for row in rows
    ]


# ============================== 定时任务 ==============================


def _job_dict(conn, row) -> dict:
    last_run = conn.execute(
        "SELECT * FROM job_runs WHERE job_id = ? ORDER BY id DESC LIMIT 1",
        (row["id"],),
    ).fetchone()
    return {
        "id": row["id"],
        "name": row["name"],
        "job_type": row["job_type"],
        "enabled": bool(row["enabled"]),
        "interval_minutes": row["interval_minutes"],
        "last_run_at": row["last_run_at"],
        "last_result": row["last_result"],
        "created_at": row["created_at"],
        "last_run": (
            {
                "id": last_run["id"],
                "started_at": last_run["started_at"],
                "finished_at": last_run["finished_at"],
                "result": last_run["result"],
                "detail": loads(last_run["detail"], {}) or {},
            }
            if last_run is not None
            else None
        ),
    }


@router.get("/jobs")
def admin_list_jobs(_admin: dict = Depends(require_permission_view("jobs"))):
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM scheduled_jobs ORDER BY id").fetchall()
        return [_job_dict(conn, row) for row in rows]


@router.post("/jobs/{job_id}/toggle")
def admin_toggle_job(
    job_id: int,
    admin: dict = Depends(require_permission("jobs")),
):
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM scheduled_jobs WHERE id = ?", (job_id,)
        ).fetchone()
        if row is None:
            return error_response("NOT_FOUND", "定时任务不存在", 404)
        conn.execute(
            "UPDATE scheduled_jobs SET enabled = 1 - enabled WHERE id = ?", (job_id,)
        )
        row = conn.execute(
            "SELECT * FROM scheduled_jobs WHERE id = ?", (job_id,)
        ).fetchone()
        result = _job_dict(conn, row)
    write_audit(admin["id"], "job_toggle", "scheduled_job", job_id, {
        "enabled": result["enabled"],
    })
    return result


@router.post("/jobs/{job_id}/run")
def admin_run_job(
    job_id: int,
    admin: dict = Depends(require_permission("jobs")),
):
    with db_session() as conn:
        exists = conn.execute(
            "SELECT 1 FROM scheduled_jobs WHERE id = ?", (job_id,)
        ).fetchone()
        if exists is None:
            return error_response("NOT_FOUND", "定时任务不存在", 404)
    result = scheduler.run_job(job_id)
    write_audit(admin["id"], "job_run", "scheduled_job", job_id, {
        "result": result["result"],
    })
    return result


@router.get("/jobs/{job_id}/runs")
def admin_list_job_runs(
    job_id: int,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    _admin: dict = Depends(require_permission_view("jobs")),
):
    offset = (page - 1) * page_size
    with db_session() as conn:
        exists = conn.execute(
            "SELECT 1 FROM scheduled_jobs WHERE id = ?", (job_id,)
        ).fetchone()
        if exists is None:
            return error_response("NOT_FOUND", "定时任务不存在", 404)
        total = conn.execute(
            "SELECT COUNT(*) FROM job_runs WHERE job_id = ?", (job_id,)
        ).fetchone()[0]
        rows = conn.execute(
            "SELECT * FROM job_runs WHERE job_id = ? "
            "ORDER BY id DESC LIMIT ? OFFSET ?",
            (job_id, page_size, offset),
        ).fetchall()
    items = [
        {
            "id": row["id"],
            "job_id": row["job_id"],
            "started_at": row["started_at"],
            "finished_at": row["finished_at"],
            "result": row["result"],
            "detail": loads(row["detail"], {}) or {},
        }
        for row in rows
    ]
    return _paged(items, int(total), page, page_size)


# ============================== AI 调用日志 ==============================

_PHONE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def _mask_sensitive(text: str) -> str:
    """日志展示前脱敏：手机号与邮箱打码。"""
    masked = _PHONE_RE.sub("1**********", text or "")
    return _EMAIL_RE.sub("***@***", masked)


@router.get("/ai-logs")
def admin_list_ai_logs(
    scene: str = Query(""),
    status: str = Query(""),
    days: int = Query(7, ge=1, le=365),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    _admin: dict = Depends(require_permission_view("ailogs")),
):
    if status and status not in ("success", "failed"):
        return error_response("INVALID_ARGUMENT", "状态仅支持 success / failed", 422)
    cutoff = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
    where = ["created_at >= ?"]
    params: list[object] = [cutoff]
    if scene:
        where.append("scene = ?")
        params.append(scene)
    if status:
        where.append("status = ?")
        params.append(status)
    clause = f"WHERE {' AND '.join(where)}"
    offset = (page - 1) * page_size
    with db_session() as conn:
        total = conn.execute(
            f"SELECT COUNT(*) FROM ai_call_logs {clause}", params
        ).fetchone()[0]
        rows = conn.execute(
            f"SELECT * FROM ai_call_logs {clause} "
            "ORDER BY id DESC LIMIT ? OFFSET ?",
            [*params, page_size, offset],
        ).fetchall()
    items = [
        {
            "id": row["id"],
            "scene": row["scene"],
            "model": row["model"],
            "prompt_version": row["prompt_version"],
            "input_summary": _mask_sensitive(row["input_summary"]),
            "output_summary": _mask_sensitive(row["output_summary"]),
            "latency_ms": row["latency_ms"],
            "tokens": row["tokens"],
            "status": row["status"],
            "interview_id": row["interview_id"],
            "created_at": row["created_at"],
        }
        for row in rows
    ]
    return _paged(items, int(total), page, page_size)


# ============================== 面试记录 ==============================

INTERVIEW_STATUSES = ("ongoing", "finished", "abandoned")


def _admin_interview_dict(row) -> dict:
    score = row["total_score"]
    return {
        "id": int(row["id"]),
        "user_id": row["user_id"],
        "username": row["username"] or "",
        "nickname": row["nickname"] or "",
        "job_title": row["job_title"] or "",
        "domain": row["domain"] or "",
        "mode": row["mode"] or "",
        "status": row["status"] or "",
        "engine": row["engine"] or "",
        "question_total": int(row["question_total"] or 0),
        "current_index": int(row["current_index"] or 0),
        "score": None if score is None else int(score),
        "created_at": row["created_at"],
        "finished_at": row["finished_at"],
    }


@router.get("/interviews")
def admin_list_interviews(
    q: str = Query(""),
    status: str = Query(""),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    _admin: dict = Depends(require_permission_view("interviews")),
):
    where: list[str] = []
    params: list[object] = []
    if status:
        if status not in INTERVIEW_STATUSES:
            return error_response("INVALID_ARGUMENT", "面试状态不合法", 422)
        where.append("i.status = ?")
        params.append(status)
    keyword = q.strip()
    if keyword:
        like = f"%{keyword}%"
        where.append(
            "(u.username LIKE ? OR u.nickname LIKE ? OR i.job_title LIKE ?)"
        )
        params.extend([like, like, like])
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    offset = (page - 1) * page_size
    with db_session() as conn:
        total = conn.execute(
            "SELECT COUNT(*) FROM interviews i "
            f"LEFT JOIN users u ON u.id = i.user_id {clause}",
            params,
        ).fetchone()[0]
        rows = conn.execute(
            "SELECT i.*, u.username, u.nickname, "
            "(SELECT r.total_score FROM reports r WHERE r.interview_id = i.id "
            " ORDER BY r.is_current DESC, r.id DESC LIMIT 1) AS total_score "
            "FROM interviews i LEFT JOIN users u ON u.id = i.user_id "
            f"{clause} ORDER BY i.id DESC LIMIT ? OFFSET ?",
            [*params, page_size, offset],
        ).fetchall()
    return _paged(
        [_admin_interview_dict(row) for row in rows], int(total), page, page_size
    )


@router.get("/interviews/{interview_id}")
def admin_interview_detail(
    interview_id: int,
    _admin: dict = Depends(require_permission_view("interviews")),
):
    """后台查看任意用户的面试详情与报告（不受归属限制）。"""
    if interview_id <= 0:
        return error_response("INVALID_ARGUMENT", "面试 ID 不合法", 422)
    with db_session() as conn:
        row = conn.execute(
            "SELECT i.*, u.username, u.nickname, "
            "(SELECT r.total_score FROM reports r WHERE r.interview_id = i.id "
            " ORDER BY r.is_current DESC, r.id DESC LIMIT 1) AS total_score "
            "FROM interviews i "
            "LEFT JOIN users u ON u.id = i.user_id WHERE i.id = ?",
            (interview_id,),
        ).fetchone()
        if not row:
            return error_response("NOT_FOUND", "面试记录不存在", 404)
        question_rows = conn.execute(
            "SELECT * FROM questions WHERE interview_id = ? ORDER BY idx",
            (interview_id,),
        ).fetchall()
        report_row = conn.execute(
            "SELECT * FROM reports WHERE interview_id = ? "
            "ORDER BY is_current DESC, id DESC LIMIT 1",
            (interview_id,),
        ).fetchone()
        detail = _admin_interview_dict(row)
        questions = [
            {
                "idx": int(item["idx"]),
                "text": item["text"] or "",
                "category": item["category"] or "",
                "dimension": item["dimension"] or "",
                "difficulty": item["difficulty"] or "",
                "answer_text": item["answer_text"] or "",
                "answer_score": item["answer_score"],
                "skipped": int(item["skipped"] or 0),
            }
            for item in question_rows
        ]
        report = None
        if report_row:
            report = {
                "id": int(report_row["id"]),
                "total_score": report_row["total_score"],
                "dimension_scores": loads(report_row["dimension_scores_json"], {}) or {},
                "strengths": loads(report_row["strengths_json"], []) or [],
                "weaknesses": loads(report_row["weaknesses_json"], []) or [],
                "suggestions": loads(report_row["suggestions_json"], []) or [],
                "hire_verdict": report_row["hire_verdict"] or "",
                "created_at": report_row["created_at"],
            }
    write_audit(
        _admin.get("id"),
        "admin_view_interview",
        "interview",
        interview_id,
        {"user_id": row["user_id"]},
    )
    return {"interview": detail, "questions": questions, "report": report}


@router.delete("/interviews/{interview_id}")
def admin_delete_interview(
    interview_id: int,
    _admin: dict = Depends(require_permission("interviews")),
):
    if interview_id <= 0:
        return error_response("INVALID_ARGUMENT", "面试 ID 不合法", 422)
    with db_session() as conn:
        row = conn.execute(
            "SELECT id, user_id FROM interviews WHERE id = ?", (interview_id,)
        ).fetchone()
        if not row:
            return error_response("NOT_FOUND", "面试记录不存在", 404)
        purge_interviews(conn, [interview_id])
        write_audit(
            _admin.get("id"),
            "admin_delete_interview",
            "interview",
            interview_id,
            {"user_id": row["user_id"]},
            conn=conn,
        )
    return {"ok": True}


# ============================== 简历 ==============================


def _admin_resume_dict(row) -> dict:
    return {
        "id": int(row["id"]),
        "user_id": row["user_id"],
        "username": row["username"] or "",
        "nickname": row["nickname"] or "",
        "filename": row["filename"] or "",
        "file_type": row["file_type"] or "",
        "domain": row["domain"] or "",
        "interview_count": int(row["interview_count"] or 0),
        "created_at": row["created_at"],
    }


@router.get("/resumes")
def admin_list_resumes(
    q: str = Query(""),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    _admin: dict = Depends(require_permission_view("resumes")),
):
    where: list[str] = []
    params: list[object] = []
    keyword = q.strip()
    if keyword:
        like = f"%{keyword}%"
        where.append("(r.filename LIKE ? OR u.username LIKE ? OR u.nickname LIKE ?)")
        params.extend([like, like, like])
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    offset = (page - 1) * page_size
    with db_session() as conn:
        total = conn.execute(
            "SELECT COUNT(*) FROM resumes r "
            f"LEFT JOIN users u ON u.id = r.user_id {clause}",
            params,
        ).fetchone()[0]
        rows = conn.execute(
            "SELECT r.*, u.username, u.nickname, "
            "(SELECT COUNT(*) FROM interviews i WHERE i.resume_id = r.id) "
            "AS interview_count "
            "FROM resumes r LEFT JOIN users u ON u.id = r.user_id "
            f"{clause} ORDER BY r.id DESC LIMIT ? OFFSET ?",
            [*params, page_size, offset],
        ).fetchall()
    return _paged(
        [_admin_resume_dict(row) for row in rows], int(total), page, page_size
    )


@router.delete("/resumes/{resume_id}")
def admin_delete_resume(
    resume_id: int,
    _admin: dict = Depends(require_permission("resumes")),
):
    if resume_id <= 0:
        return error_response("INVALID_ARGUMENT", "简历 ID 不合法", 422)
    with db_session() as conn:
        row = conn.execute(
            "SELECT id, user_id, filename FROM resumes WHERE id = ?", (resume_id,)
        ).fetchone()
        if not row:
            return error_response("NOT_FOUND", "简历不存在", 404)
        interview_ids = [
            item["id"]
            for item in conn.execute(
                "SELECT id FROM interviews WHERE resume_id = ?", (resume_id,)
            ).fetchall()
        ]
        if interview_ids:
            purge_interviews(conn, interview_ids)
        conn.execute("DELETE FROM screenings WHERE resume_id = ?", (resume_id,))
        conn.execute("DELETE FROM resume_analysis WHERE resume_id = ?", (resume_id,))
        conn.execute("DELETE FROM resumes WHERE id = ?", (resume_id,))
        write_audit(
            _admin.get("id"),
            "admin_delete_resume",
            "resume",
            resume_id,
            {"filename": row["filename"], "interviews": len(interview_ids)},
            conn=conn,
        )
    return {"ok": True}


# ============================== 公告通知 ==============================

ANNOUNCEMENT_LEVELS = ("info", "warning", "success")
ANNOUNCEMENT_STATUSES = ("draft", "published")


def _normalize_time(value: str | None) -> str:
    text = (value or "").strip().replace("T", " ")
    if not text:
        return ""
    if len(text) == 16:
        text += ":00"
    return text[:19]


def _announcement_dict(row) -> dict:
    return {
        "id": int(row["id"]),
        "title": row["title"] or "",
        "content": row["content"] or "",
        "level": row["level"] or "info",
        "status": row["status"] or "draft",
        "pinned": int(row["pinned"] or 0),
        "starts_at": row["starts_at"] or "",
        "ends_at": row["ends_at"] or "",
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


class AnnouncementCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=5000)
    level: str = "info"
    status: str = "draft"
    pinned: int = 0
    starts_at: str = ""
    ends_at: str = ""


class AnnouncementUpdate(BaseModel):
    title: str | None = None
    content: str | None = None
    level: str | None = None
    status: str | None = None
    pinned: int | None = None
    starts_at: str | None = None
    ends_at: str | None = None


@router.get("/announcements")
def admin_list_announcements(
    q: str = Query(""),
    status: str = Query(""),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    _admin: dict = Depends(require_permission_view("announcements")),
):
    where: list[str] = []
    params: list[object] = []
    if status:
        if status not in ANNOUNCEMENT_STATUSES:
            return error_response("INVALID_ARGUMENT", "公告状态不合法", 422)
        where.append("status = ?")
        params.append(status)
    keyword = q.strip()
    if keyword:
        where.append("(title LIKE ? OR content LIKE ?)")
        like = f"%{keyword}%"
        params.extend([like, like])
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    offset = (page - 1) * page_size
    with db_session() as conn:
        total = conn.execute(
            f"SELECT COUNT(*) FROM announcements {clause}", params
        ).fetchone()[0]
        rows = conn.execute(
            f"SELECT * FROM announcements {clause} "
            "ORDER BY pinned DESC, id DESC LIMIT ? OFFSET ?",
            [*params, page_size, offset],
        ).fetchall()
    return _paged(
        [_announcement_dict(row) for row in rows], int(total), page, page_size
    )


@router.post("/announcements")
def admin_create_announcement(
    payload: AnnouncementCreate,
    _admin: dict = Depends(require_permission("announcements")),
):
    if payload.level not in ANNOUNCEMENT_LEVELS:
        return error_response("INVALID_ARGUMENT", "公告级别不合法", 422)
    if payload.status not in ANNOUNCEMENT_STATUSES:
        return error_response("INVALID_ARGUMENT", "公告状态不合法", 422)
    if payload.pinned not in (0, 1):
        return error_response("INVALID_ARGUMENT", "置顶仅支持 0 或 1", 422)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with db_session() as conn:
        conn.execute(
            "INSERT INTO announcements (title, content, level, status, pinned, "
            "starts_at, ends_at, created_by, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                payload.title.strip(),
                payload.content.strip(),
                payload.level,
                payload.status,
                payload.pinned,
                _normalize_time(payload.starts_at),
                _normalize_time(payload.ends_at),
                _admin.get("id"),
                now,
                now,
            ),
        )
        row = conn.execute(
            "SELECT * FROM announcements ORDER BY id DESC LIMIT 1"
        ).fetchone()
        write_audit(
            _admin.get("id"),
            "admin_create_announcement",
            "announcement",
            int(row["id"]),
            {"title": row["title"]},
            conn=conn,
        )
    return _announcement_dict(row)


@router.put("/announcements/{announcement_id}")
def admin_update_announcement(
    announcement_id: int,
    payload: AnnouncementUpdate,
    _admin: dict = Depends(require_permission("announcements")),
):
    updates: list[str] = []
    params: list[object] = []
    if payload.title is not None:
        title = payload.title.strip()
        if not title:
            return error_response("INVALID_ARGUMENT", "公告标题不能为空", 422)
        updates.append("title = ?")
        params.append(title)
    if payload.content is not None:
        content = payload.content.strip()
        if not content:
            return error_response("INVALID_ARGUMENT", "公告内容不能为空", 422)
        updates.append("content = ?")
        params.append(content)
    if payload.level is not None:
        if payload.level not in ANNOUNCEMENT_LEVELS:
            return error_response("INVALID_ARGUMENT", "公告级别不合法", 422)
        updates.append("level = ?")
        params.append(payload.level)
    if payload.status is not None:
        if payload.status not in ANNOUNCEMENT_STATUSES:
            return error_response("INVALID_ARGUMENT", "公告状态不合法", 422)
        updates.append("status = ?")
        params.append(payload.status)
    if payload.pinned is not None:
        if payload.pinned not in (0, 1):
            return error_response("INVALID_ARGUMENT", "置顶仅支持 0 或 1", 422)
        updates.append("pinned = ?")
        params.append(payload.pinned)
    if payload.starts_at is not None:
        updates.append("starts_at = ?")
        params.append(_normalize_time(payload.starts_at))
    if payload.ends_at is not None:
        updates.append("ends_at = ?")
        params.append(_normalize_time(payload.ends_at))
    if not updates:
        return error_response("INVALID_ARGUMENT", "没有需要更新的字段", 422)
    updates.append("updated_at = ?")
    params.append(datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    with db_session() as conn:
        row = conn.execute(
            "SELECT id FROM announcements WHERE id = ?", (announcement_id,)
        ).fetchone()
        if not row:
            return error_response("NOT_FOUND", "公告不存在", 404)
        conn.execute(
            f"UPDATE announcements SET {', '.join(updates)} WHERE id = ?",
            [*params, announcement_id],
        )
        row = conn.execute(
            "SELECT * FROM announcements WHERE id = ?", (announcement_id,)
        ).fetchone()
        write_audit(
            _admin.get("id"),
            "admin_update_announcement",
            "announcement",
            announcement_id,
            {"fields": [item.split(" = ")[0] for item in updates]},
            conn=conn,
        )
    return _announcement_dict(row)


@router.delete("/announcements/{announcement_id}")
def admin_delete_announcement(
    announcement_id: int,
    _admin: dict = Depends(require_permission("announcements")),
):
    with db_session() as conn:
        row = conn.execute(
            "SELECT id, title FROM announcements WHERE id = ?", (announcement_id,)
        ).fetchone()
        if not row:
            return error_response("NOT_FOUND", "公告不存在", 404)
        conn.execute("DELETE FROM announcements WHERE id = ?", (announcement_id,))
        write_audit(
            _admin.get("id"),
            "admin_delete_announcement",
            "announcement",
            announcement_id,
            {"title": row["title"]},
            conn=conn,
        )
    return {"ok": True}


@public_router.get("/api/announcements")
def public_announcements():
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with db_session() as conn:
        rows = conn.execute(
            "SELECT id, title, content, level, pinned, starts_at, ends_at "
            "FROM announcements WHERE status = 'published' "
            "AND (starts_at = '' OR starts_at <= ?) "
            "AND (ends_at = '' OR ends_at >= ?) "
            "ORDER BY pinned DESC, id DESC LIMIT 5",
            (now, now),
        ).fetchall()
    return {
        "items": [
            {
                "id": int(row["id"]),
                "title": row["title"] or "",
                "content": row["content"] or "",
                "level": row["level"] or "info",
                "pinned": int(row["pinned"] or 0),
            }
            for row in rows
        ]
    }


# ============================== 审计日志 ==============================


@router.get("/audit-trail")
def admin_audit_trail(
    q: str = Query(""),
    action: str = Query(""),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    _admin: dict = Depends(require_permission_view("audit")),
):
    where: list[str] = []
    params: list[object] = []
    if action.strip():
        where.append("a.action LIKE ?")
        params.append(f"%{action.strip()}%")
    keyword = q.strip()
    if keyword:
        like = f"%{keyword}%"
        where.append("(u.username LIKE ? OR u.nickname LIKE ? OR a.target_type LIKE ?)")
        params.extend([like, like, like])
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    offset = (page - 1) * page_size
    with db_session() as conn:
        total = conn.execute(
            "SELECT COUNT(*) FROM audit_logs a "
            f"LEFT JOIN users u ON u.id = a.user_id {clause}",
            params,
        ).fetchone()[0]
        rows = conn.execute(
            "SELECT a.*, u.username, u.nickname FROM audit_logs a "
            f"LEFT JOIN users u ON u.id = a.user_id {clause} "
            "ORDER BY a.id DESC LIMIT ? OFFSET ?",
            [*params, page_size, offset],
        ).fetchall()
    items = [
        {
            "id": int(row["id"]),
            "user_id": row["user_id"],
            "username": row["username"] or "",
            "nickname": row["nickname"] or "",
            "action": row["action"],
            "target_type": row["target_type"],
            "target_id": row["target_id"],
            "detail": loads(row["detail_json"], {}) or {},
            "created_at": row["created_at"],
        }
        for row in rows
    ]
    return _paged(items, int(total), page, page_size)
