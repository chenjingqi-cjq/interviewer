"""RBAC 角色权限管理：角色 CRUD、权限校验依赖、越权审计查询。"""

from __future__ import annotations

import json
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from ..db import db_session, dumps, loads
from ..models import error_response
from ..services.audit import write_audit
from .auth import current_user, require_admin, require_permission

router = APIRouter(
    prefix="/api/admin/rbac", tags=["admin-rbac"], dependencies=[Depends(require_admin)]
)

# 权限模块清单：与运营后台 Tab 一一对应，供角色配置勾选。
ADMIN_PERMISSION_MODULES = [
    {"code": "dashboard", "name": "数据看板"},
    {"code": "users", "name": "用户管理"},
    {"code": "interviews", "name": "面试记录"},
    {"code": "resumes", "name": "简历管理"},
    {"code": "positions", "name": "岗位"},
    {"code": "questions", "name": "题库"},
    {"code": "knowledge", "name": "知识点"},
    {"code": "templates", "name": "面试模板"},
    {"code": "scoring", "name": "评分规则"},
    {"code": "moderation", "name": "内容审核"},
    {"code": "feedback", "name": "反馈"},
    {"code": "announcements", "name": "公告通知"},
    {"code": "funnel", "name": "漏斗"},
    {"code": "ops", "name": "运维"},
    {"code": "audit", "name": "审计日志"},
    {"code": "dimensions", "name": "能力维度"},
    {"code": "capmodels", "name": "能力模型"},
    {"code": "settings", "name": "系统设置"},
    {"code": "dicts", "name": "字典参数"},
    {"code": "jobs", "name": "定时任务"},
    {"code": "ailogs", "name": "AI 日志"},
    {"code": "rbac", "name": "角色权限"},
]

# 只读动作白名单：审计员角色自动获得所有模块 view 权限。
READONLY_MODULES = {m["code"] for m in ADMIN_PERMISSION_MODULES}


class RoleCreate(BaseModel):
    code: str = Field(min_length=2, max_length=50)
    name: str = Field(min_length=1, max_length=100)
    description: str = ""
    permissions: list[str] = Field(default_factory=list)


class RoleUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    permissions: list[str] | None = None


class RoleAssign(BaseModel):
    role_id: int


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _role_dict(row) -> dict:
    return {
        "id": row["id"],
        "code": row["code"],
        "name": row["name"],
        "description": row["description"],
        "permissions": loads(row["permissions_json"], []) or [],
        "builtin": bool(row["builtin"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _check_permission_code(code: str) -> str | None:
    if code not in READONLY_MODULES:
        return f"未知权限模块: {code}"
    return None


@router.get("/roles")
def list_roles(_admin: dict = Depends(require_permission("rbac"))):
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM roles ORDER BY builtin DESC, id ASC").fetchall()
    return [_role_dict(r) for r in rows]


@router.get("/permissions")
def list_permission_modules(_admin: dict = Depends(require_permission("rbac"))):
    return ADMIN_PERMISSION_MODULES


@router.post("/roles", status_code=201)
def create_role(payload: RoleCreate, admin: dict = Depends(require_permission("rbac"))):
    for perm in payload.permissions:
        msg = _check_permission_code(perm)
        if msg:
            return error_response("INVALID_PERMISSION", msg, 422)
    with db_session() as conn:
        existing = conn.execute(
            "SELECT id FROM roles WHERE code = ?", (payload.code.strip(),)
        ).fetchone()
        if existing is not None:
            return error_response("DUPLICATE", "角色编码已存在", 409)
        cursor = conn.execute(
            "INSERT INTO roles (code, name, description, permissions_json, builtin, "
            "created_at, updated_at) VALUES (?, ?, ?, ?, 0, ?, ?)",
            (
                payload.code.strip(),
                payload.name.strip(),
                payload.description,
                dumps(payload.permissions),
                _now(),
                _now(),
            ),
        )
        row = conn.execute(
            "SELECT * FROM roles WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()
    write_audit(admin["id"], "role_create", "role", row["id"], {"code": payload.code})
    return _role_dict(row)


@router.put("/roles/{role_id}")
def update_role(role_id: int, payload: RoleUpdate, admin: dict = Depends(require_permission("rbac"))):
    with db_session() as conn:
        row = conn.execute("SELECT * FROM roles WHERE id = ?", (role_id,)).fetchone()
        if row is None:
            return error_response("NOT_FOUND", "角色不存在", 404)
        if row["builtin"] and payload.permissions is not None:
            return error_response("FORBIDDEN", "内置角色权限不可修改", 403)
        updates: list[str] = []
        params: list[object] = []
        if payload.name is not None:
            updates.append("name = ?")
            params.append(payload.name.strip())
        if payload.description is not None:
            updates.append("description = ?")
            params.append(payload.description)
        if payload.permissions is not None:
            for perm in payload.permissions:
                msg = _check_permission_code(perm)
                if msg:
                    return error_response("INVALID_PERMISSION", msg, 422)
            updates.append("permissions_json = ?")
            params.append(dumps(payload.permissions))
        if not updates:
            return error_response("INVALID_ARGUMENT", "至少提供一个待更新字段", 422)
        updates.append("updated_at = ?")
        params.extend([_now(), role_id])
        conn.execute(f"UPDATE roles SET {', '.join(updates)} WHERE id = ?", params)
        row = conn.execute("SELECT * FROM roles WHERE id = ?", (role_id,)).fetchone()
    write_audit(admin["id"], "role_update", "role", role_id, {
        "fields": [u.split(" = ")[0] for u in updates[:-1]],
    })
    return _role_dict(row)


@router.delete("/roles/{role_id}")
def delete_role(role_id: int, admin: dict = Depends(require_permission("rbac"))):
    with db_session() as conn:
        row = conn.execute("SELECT * FROM roles WHERE id = ?", (role_id,)).fetchone()
        if row is None:
            return error_response("NOT_FOUND", "角色不存在", 404)
        if row["builtin"]:
            return error_response("FORBIDDEN", "内置角色不可删除", 403)
        referenced = conn.execute(
            "SELECT COUNT(*) FROM users WHERE role_id = ?", (role_id,)
        ).fetchone()[0]
        if referenced:
            return error_response("ROLE_IN_USE", "角色已绑定用户，无法删除", 409)
        conn.execute("DELETE FROM roles WHERE id = ?", (role_id,))
    write_audit(admin["id"], "role_delete", "role", role_id, {"code": row["code"]})
    return {"id": role_id, "deleted": True}


@router.get("/users")
def list_users_with_roles(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    keyword: str = Query(""),
    _admin: dict = Depends(require_permission("rbac")),
):
    where = ""
    params: list[object] = []
    if keyword:
        where = "WHERE username LIKE ? OR nickname LIKE ?"
        params.extend([f"%{keyword}%", f"%{keyword}%"])
    offset = (page - 1) * page_size
    with db_session() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM users {where}", params).fetchone()[0]
        rows = conn.execute(
            f"SELECT u.*, r.name as role_name, r.code as role_code FROM users u "
            f"LEFT JOIN roles r ON u.role_id = r.id {where} "
            f"ORDER BY u.id DESC LIMIT ? OFFSET ?",
            [*params, page_size, offset],
        ).fetchall()
    items = []
    for row in rows:
        items.append({
            "id": row["id"],
            "username": row["username"],
            "nickname": row["nickname"],
            "role": row["role"],
            "role_id": row["role_id"],
            "role_name": row["role_name"],
            "status": row["status"],
            "created_at": row["created_at"],
        })
    return {"items": items, "total": total, "page": page, "page_size": page_size}


@router.put("/users/{user_id}/role")
def assign_user_role(
    user_id: int,
    payload: RoleAssign,
    admin: dict = Depends(require_permission("rbac")),
):
    with db_session() as conn:
        user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if user is None:
            return error_response("NOT_FOUND", "用户不存在", 404)
        role = conn.execute("SELECT * FROM roles WHERE id = ?", (payload.role_id,)).fetchone()
        if role is None:
            return error_response("NOT_FOUND", "角色不存在", 404)
        conn.execute(
            "UPDATE users SET role_id = ? WHERE id = ?",
            (payload.role_id, user_id),
        )
        # 同步旧 role 字段，保证兼容
        if role["code"] == "admin":
            conn.execute("UPDATE users SET role = 'admin' WHERE id = ?", (user_id,))
        else:
            conn.execute("UPDATE users SET role = 'candidate' WHERE id = ?", (user_id,))
    write_audit(admin["id"], "user_role_assign", "user", user_id, {
        "role_id": payload.role_id,
        "role_code": role["code"],
    })
    return {"id": user_id, "role_id": payload.role_id, "role_code": role["code"]}


@router.get("/audit-logs")
def list_rbac_audit_logs(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    action: str = Query(""),
    _admin: dict = Depends(require_permission("rbac")),
):
    where = "WHERE action LIKE 'rbac_%'"
    params: list[object] = []
    if action:
        where += " AND action = ?"
        params.append(action)
    offset = (page - 1) * page_size
    with db_session() as conn:
        total = conn.execute(
            f"SELECT COUNT(*) FROM audit_logs {where}", params
        ).fetchone()[0]
        rows = conn.execute(
            f"SELECT * FROM audit_logs {where} ORDER BY id DESC LIMIT ? OFFSET ?",
            [*params, page_size, offset],
        ).fetchall()
    items = []
    for row in rows:
        items.append({
            "id": row["id"],
            "user_id": row["user_id"],
            "action": row["action"],
            "target_type": row["target_type"],
            "target_id": row["target_id"],
            "detail": loads(row["detail_json"], {}) or {},
            "created_at": row["created_at"],
        })
    return {"items": items, "total": total, "page": page, "page_size": page_size}
