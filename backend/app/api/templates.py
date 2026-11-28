"""岗位模板库：内置模板 + 用户模板的增删改查。"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import BaseModel, Field

from ..db import db_session, dumps, loads
from ..models import error_response
from ..services.job_domain import detect_domain, domain_label
from .auth import current_user

router = APIRouter(prefix="/api/templates", tags=["templates"])


class TemplatePayload(BaseModel):
    title: str = ""
    jd_text: str = ""
    skills: list[str] = Field(default_factory=list)
    domain: str = ""


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _template_dict(row) -> dict:
    return {
        "id": row["id"],
        "title": row["title"],
        "jd_text": row["jd_text"],
        "skills": loads(row["skills_json"], []) or [],
        "domain": row["domain"] or "it",
        "domain_label": domain_label(row["domain"] or "it"),
        "builtin": bool(row["builtin"]),
        "created_at": row["created_at"],
    }


_BUILTIN_TEMPLATES = [
    {
        "title": "后端工程师",
        "domain": "it",
        "skills": ["Java", "Python", "MySQL", "Redis", "消息队列", "微服务", "Linux"],
        "jd_text": (
            "岗位职责：\n"
            "1. 负责核心业务后端服务的设计与开发，保证高并发场景下的稳定性；\n"
            "2. 参与系统架构演进，优化接口性能与数据一致性；\n"
            "3. 编写单元测试与技术文档，参与代码评审。\n"
            "任职要求：\n"
            "1. 3 年以上后端开发经验，熟悉 Java 或 Python；\n"
            "2. 熟悉 MySQL、Redis、消息队列等常用中间件；\n"
            "3. 了解微服务架构与分布式事务，有线上排障经验优先。"
        ),
    },
    {
        "title": "前端工程师",
        "domain": "it",
        "skills": ["JavaScript", "TypeScript", "React", "Vue", "CSS", "Webpack"],
        "jd_text": (
            "岗位职责：\n"
            "1. 负责 Web 产品的前端页面开发与性能优化；\n"
            "2. 参与组件库与前端工程化建设；\n"
            "3. 与产品、后端协作推进需求高质量交付。\n"
            "任职要求：\n"
            "1. 2 年以上前端经验，熟悉 React 或 Vue 生态；\n"
            "2. 熟悉 JavaScript/TypeScript 与常见构建工具；\n"
            "3. 关注用户体验，有复杂表单或可视化项目经验优先。"
        ),
    },
    {
        "title": "数据分析师",
        "domain": "it",
        "skills": ["SQL", "Python", "Excel", "Tableau", "统计学", "Pandas"],
        "jd_text": (
            "岗位职责：\n"
            "1. 搭建业务指标体系，输出周期性经营分析报告；\n"
            "2. 通过数据定位业务问题，给出可执行的优化建议；\n"
            "3. 建设数据看板，支持业务自助取数。\n"
            "任职要求：\n"
            "1. 2 年以上数据分析经验，熟练使用 SQL 与 Python；\n"
            "2. 掌握常见统计方法，熟悉可视化工具；\n"
            "3. 有增长或运营分析经验优先。"
        ),
    },
    {
        "title": "水生动物医学",
        "domain": "aquatic",
        "skills": ["水产养殖", "病理", "病原", "检疫", "水质", "疫苗", "兽药"],
        "jd_text": (
            "岗位职责：\n"
            "1. 负责养殖水生动物的疾病诊断、防控与治疗；\n"
            "2. 开展病原检测、药敏试验与流行病学调查；\n"
            "3. 制定免疫程序与生物安全管理规范，指导一线养殖。\n"
            "任职要求：\n"
            "1. 水生动物医学、水产养殖等相关专业，2 年以上一线经验；\n"
            "2. 熟悉常见鱼虾病害的诊断与处置流程；\n"
            "3. 具备执业兽医（水生生物类）资格者优先。"
        ),
    },
    {
        "title": "水产养殖",
        "domain": "aquatic",
        "skills": ["水产养殖", "水质", "饲料", "育苗", "池塘", "溶解氧", "氨氮"],
        "jd_text": (
            "岗位职责：\n"
            "1. 负责养殖池塘的日常管理，包括水质调控、投喂与巡塘；\n"
            "2. 记录养殖数据，分析成活率与饵料系数；\n"
            "3. 配合病害防控与苗种培育工作。\n"
            "任职要求：\n"
            "1. 水产养殖相关专业，1 年以上养殖一线经验；\n"
            "2. 熟悉常见水质指标（溶解氧、氨氮、亚硝酸盐）的调控方法；\n"
            "3. 能吃苦耐劳，适应驻场工作。"
        ),
    },
    {
        "title": "鱼病防治",
        "domain": "aquatic",
        "skills": ["鱼病", "病理", "病原", "消毒", "渔药", "药敏", "水质"],
        "jd_text": (
            "岗位职责：\n"
            "1. 负责养殖鱼类病害的现场诊断与防治方案制定；\n"
            "2. 开展水质监测与病原分离鉴定；\n"
            "3. 指导养殖户规范用药，落实休药期管理。\n"
            "任职要求：\n"
            "1. 水产或兽医相关专业，2 年以上鱼病防治经验；\n"
            "2. 熟悉常见细菌病、寄生虫病的诊断与用药规范；\n"
            "3. 有实验室检测经验者优先。"
        ),
    },
]


def seed_builtin_templates() -> None:
    """启动时调用：仅当模板表为空时写入内置模板。"""
    with db_session() as conn:
        count = conn.execute("SELECT COUNT(*) AS count FROM job_templates").fetchone()
        if count["count"]:
            return
        created_at = _now()
        for template in _BUILTIN_TEMPLATES:
            conn.execute(
                "INSERT INTO job_templates (title, jd_text, skills_json, domain, "
                "builtin, created_at) VALUES (?, ?, ?, ?, 1, ?)",
                (
                    template["title"],
                    template["jd_text"],
                    dumps(template["skills"]),
                    template["domain"],
                    created_at,
                ),
            )


@router.get("")
def list_templates(user: dict = Depends(current_user)):
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM job_templates WHERE user_id IS NULL OR user_id = ? "
            "ORDER BY builtin DESC, id ASC",
            (user["id"],),
        ).fetchall()
    return {"items": [_template_dict(row) for row in rows], "total": len(rows)}


@router.post("")
def create_template(payload: TemplatePayload, user: dict = Depends(current_user)):
    title = payload.title.strip()
    if not title:
        return error_response("TITLE_REQUIRED", "请填写模板名称", 422)
    jd_text = payload.jd_text.strip()
    domain = payload.domain.strip() or detect_domain(title, jd_text)
    if domain not in ("it", "aquatic"):
        domain = detect_domain(title, jd_text)
    created_at = _now()
    with db_session() as conn:
        cursor = conn.execute(
            "INSERT INTO job_templates (user_id, title, jd_text, skills_json, domain, "
            "builtin, created_at) VALUES (?, ?, ?, ?, ?, 0, ?)",
            (user["id"], title, jd_text, dumps(payload.skills or []), domain, created_at),
        )
        row = conn.execute(
            "SELECT * FROM job_templates WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()
    return _template_dict(row)


@router.put("/{template_id}")
def update_template(
    template_id: int, payload: TemplatePayload, user: dict = Depends(current_user)
):
    title = payload.title.strip()
    if not title:
        return error_response("TITLE_REQUIRED", "请填写模板名称", 422)
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM job_templates WHERE id = ?", (template_id,)
        ).fetchone()
        if not row:
            return error_response("NOT_FOUND", "模板不存在", 404)
        if row["builtin"]:
            return error_response("BUILTIN_TEMPLATE", "内置模板不可修改", 409)
        if row["user_id"] != user["id"]:
            return error_response("NOT_FOUND", "模板不存在", 404)
        jd_text = payload.jd_text.strip()
        domain = payload.domain.strip() or row["domain"] or "it"
        if domain not in ("it", "aquatic"):
            domain = row["domain"] or "it"
        conn.execute(
            "UPDATE job_templates SET title = ?, jd_text = ?, skills_json = ?, "
            "domain = ? WHERE id = ?",
            (title, jd_text, dumps(payload.skills or []), domain, template_id),
        )
        updated = conn.execute(
            "SELECT * FROM job_templates WHERE id = ?", (template_id,)
        ).fetchone()
    return _template_dict(updated)


@router.delete("/{template_id}")
def delete_template(template_id: int, user: dict = Depends(current_user)):
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM job_templates WHERE id = ?", (template_id,)
        ).fetchone()
        if not row:
            return error_response("NOT_FOUND", "模板不存在", 404)
        if row["builtin"]:
            return error_response("BUILTIN_TEMPLATE", "内置模板不可删除", 409)
        if row["user_id"] != user["id"]:
            return error_response("NOT_FOUND", "模板不存在", 404)
        conn.execute(
            "DELETE FROM job_templates WHERE id = ? AND user_id = ?",
            (template_id, user["id"]),
        )
    return Response(status_code=204)
