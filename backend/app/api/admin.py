"""运营后台接口：数据看板与用户管理，按 RBAC 模块权限控制。"""

from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from ..db import db_session
from ..models import error_response
from ..services.audit import write_audit
from ..services.auth import hash_password
from ..services.settings import list_settings, save_settings
from .auth import require_admin, require_permission, require_permission_view
from .interviews import _answered_count, _interview_dict, _sweep_expired

# 运营后台整体只对管理员开放：非 admin 账号即使带 RBAC 权限也会被 403 拒绝。
router = APIRouter(
    prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)]
)


class UpdateUserRequest(BaseModel):
    status: str | None = None
    role: str | None = None


class BanRequest(BaseModel):
    reason: str = Field("", max_length=100)
    days: int = 0


class ResetPasswordRequest(BaseModel):
    new_password: str = Field(min_length=6, max_length=32)


class SettingsRequest(BaseModel):
    values: dict[str, object] = {}


def _mask_phone(phone: str | None) -> str | None:
    phone = (phone or "").strip()
    if not phone:
        return None
    if len(phone) >= 7:
        return f"{phone[:3]}****{phone[-4:]}"
    return "****"


def _user_row_to_dict(row) -> dict:
    keys = row.keys()
    return {
        "id": row["id"],
        "username": row["username"],
        "nickname": row["nickname"] or row["username"],
        "phone_masked": _mask_phone(row["phone"]),
        "role": row["role"],
        "status": row["status"],
        "is_guest": bool(row["is_guest"]),
        "created_at": row["created_at"],
        "last_login_at": row["last_login_at"],
        "ban_reason": row["ban_reason"] if "ban_reason" in keys else None,
        "banned_at": row["banned_at"] if "banned_at" in keys else None,
        "banned_until": row["banned_until"] if "banned_until" in keys else None,
    }


@router.get("/dashboard")
def dashboard(_admin: dict = Depends(require_permission_view("dashboard"))):
    """运营数据看板：用户、面试、完成率、平均分、趋势、薄弱知识点、岗位分布。"""
    now = datetime.now()
    cutoff_7d = (now - timedelta(days=7)).isoformat(timespec="seconds")
    with db_session() as conn:
        total_users = conn.execute(
            "SELECT COUNT(*) FROM users WHERE status = 'active'"
        ).fetchone()[0]
        total_interviews = conn.execute("SELECT COUNT(*) FROM interviews").fetchone()[0]

        # 完成率：已结束（finished/expired）且有报告的面试数 / 总面试数
        if total_interviews:
            completed_with_report = conn.execute(
                "SELECT COUNT(DISTINCT i.id) FROM interviews i "
                "JOIN reports r ON r.interview_id = i.id "
                "WHERE i.status IN ('finished', 'expired')"
            ).fetchone()[0]
            completion_rate = round(completed_with_report / total_interviews * 100, 2)
        else:
            completion_rate = 0.0

        avg_score_row = conn.execute(
            "SELECT AVG(total_score) FROM reports WHERE is_current = 1"
        ).fetchone()[0]
        avg_score = round(float(avg_score_row), 2) if avg_score_row is not None else 0.0

        # 近 7 日每日面试数趋势
        trend_rows = conn.execute(
            "SELECT substr(created_at, 1, 10) AS day, COUNT(*) AS cnt "
            "FROM interviews WHERE created_at >= ? "
            "GROUP BY day ORDER BY day ASC",
            (cutoff_7d,),
        ).fetchall()
        trend_7d = [{"date": row["day"], "count": int(row["cnt"])} for row in trend_rows]

        # 薄弱知识点 Top10：基于训练计划知识点出现次数
        weak_rows = conn.execute(
            "SELECT knowledge_point AS name, COUNT(*) AS cnt "
            "FROM training_plans GROUP BY knowledge_point "
            "ORDER BY cnt DESC, name ASC LIMIT 10"
        ).fetchall()
        weak_points_top10 = [
            {"name": row["name"], "count": int(row["cnt"])} for row in weak_rows
        ]

        # 岗位分布 Top5
        job_rows = conn.execute(
            "SELECT job_title, COUNT(*) AS cnt FROM interviews "
            "WHERE job_title IS NOT NULL AND job_title != '' "
            "GROUP BY job_title ORDER BY cnt DESC, job_title ASC LIMIT 5"
        ).fetchall()
        jobs_top5 = [
            {"job_title": row["job_title"], "count": int(row["cnt"])}
            for row in job_rows
        ]

        new_users_7d = conn.execute(
            "SELECT COUNT(*) FROM users WHERE created_at >= ?", (cutoff_7d,)
        ).fetchone()[0]

    return {
        "total_users": int(total_users),
        "total_interviews": int(total_interviews),
        "completion_rate": completion_rate,
        "avg_score": avg_score,
        "trend_7d": trend_7d,
        "weak_points_top10": weak_points_top10,
        "jobs_top5": jobs_top5,
        "new_users_7d": int(new_users_7d),
    }


@router.get("/users")
def list_users(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    q: str = Query("", max_length=50),
    status: str = Query(""),
    _admin: dict = Depends(require_permission_view("users")),
):
    """用户列表：支持用户名/昵称/手机号搜索与状态筛选，并带运营统计。"""
    where: list[str] = []
    params: list[object] = []
    keyword = (q or "").strip()
    if keyword:
        like = f"%{keyword}%"
        where.append("(u.username LIKE ? OR u.nickname LIKE ? OR u.phone LIKE ?)")
        params.extend([like, like, like])
    if status in ("active", "disabled"):
        where.append("u.status = ?")
        params.append(status)
    where_sql = ("WHERE " + " AND ".join(where)) if where else ""
    offset = (page - 1) * page_size
    with db_session() as conn:
        total = conn.execute(
            f"SELECT COUNT(*) FROM users u {where_sql}", params
        ).fetchone()[0]
        rows = conn.execute(
            "SELECT u.*, "
            "(SELECT COUNT(*) FROM interviews i WHERE i.user_id = u.id) AS interview_count, "
            "(SELECT COUNT(*) FROM resumes r WHERE r.user_id = u.id) AS resume_count, "
            "(SELECT ROUND(AVG(rep.total_score), 1) FROM reports rep "
            " JOIN interviews i2 ON i2.id = rep.interview_id "
            " WHERE i2.user_id = u.id AND rep.is_current = 1) AS avg_score "
            f"FROM users u {where_sql} "
            "ORDER BY u.created_at DESC, u.id DESC LIMIT ? OFFSET ?",
            [*params, page_size, offset],
        ).fetchall()
    items = []
    for row in rows:
        item = _user_row_to_dict(row)
        item["interview_count"] = int(row["interview_count"])
        item["resume_count"] = int(row["resume_count"])
        item["avg_score"] = (
            float(row["avg_score"]) if row["avg_score"] is not None else None
        )
        items.append(item)
    return {"items": items, "total": int(total), "page": page, "page_size": page_size}


@router.get("/users/{user_id}")
def get_user_detail(
    user_id: int,
    _admin: dict = Depends(require_permission_view("users")),
):
    """用户详情：基础资料、运营统计、协议同意记录与最近面试。"""
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if row is None:
            return error_response("NOT_FOUND", "用户不存在", 404)
        # 后台只是查看，不做报告补生成：否则点一次用户详情可能串行等多次 LLM。
        _sweep_expired(conn, user_id, generate_reports=False)
        stats = conn.execute(
            "SELECT "
            "(SELECT COUNT(*) FROM interviews WHERE user_id = ?) AS interviews, "
            "(SELECT COUNT(*) FROM interviews WHERE user_id = ? "
            " AND status IN ('finished', 'expired')) AS finished, "
            "(SELECT COUNT(*) FROM resumes WHERE user_id = ?) AS resumes, "
            "(SELECT COUNT(*) FROM batches WHERE user_id = ?) AS batches, "
            "(SELECT ROUND(AVG(r.total_score), 1) FROM reports r "
            " WHERE r.is_current = 1 AND r.interview_id IN "
            " (SELECT id FROM interviews WHERE user_id = ?)) AS avg_score",
            (user_id, user_id, user_id, user_id, user_id),
        ).fetchone()
        consent_rows = conn.execute(
            "SELECT consent_type, granted, version, granted_at, revoked_at "
            "FROM user_consents WHERE user_id = ? ORDER BY consent_type",
            (user_id,),
        ).fetchall()
        recent = conn.execute(
            "SELECT id, job_title, status, created_at FROM interviews "
            "WHERE user_id = ? ORDER BY created_at DESC, id DESC LIMIT 5",
            (user_id,),
        ).fetchall()

    user = _user_row_to_dict(row)
    return {
        "user": user,
        "stats": {
            "interviews": int(stats["interviews"]),
            "finished": int(stats["finished"]),
            "resumes": int(stats["resumes"]),
            "batches": int(stats["batches"]),
            "avg_score": (
                float(stats["avg_score"]) if stats["avg_score"] is not None else None
            ),
        },
        "consents": [
            {
                "consent_type": item["consent_type"],
                "granted": bool(item["granted"]),
                "version": item["version"],
                "granted_at": item["granted_at"],
                "revoked_at": item["revoked_at"],
            }
            for item in consent_rows
        ],
        "recent_interviews": [
            {
                "id": item["id"],
                "job_title": item["job_title"],
                "status": item["status"],
                "created_at": item["created_at"],
            }
            for item in recent
        ],
    }


@router.post("/users/{user_id}/ban")
def ban_user(
    user_id: int,
    payload: BanRequest,
    admin: dict = Depends(require_permission("users")),
):
    """封禁用户：记录原因与到期时间，立即撤销全部会话使其退出登录。"""
    if user_id == admin["id"]:
        return error_response("CANNOT_BAN_SELF", "不能封禁自己", 403)
    reason = (payload.reason or "").strip() or "违反平台使用规范"
    days = max(0, min(int(payload.days or 0), 3650))
    now = datetime.now()
    banned_until = (
        (now + timedelta(days=days)).isoformat(timespec="seconds") if days else None
    )
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if row is None:
            return error_response("NOT_FOUND", "用户不存在", 404)
        if row["username"] == "local":
            return error_response("CANNOT_BAN_BUILTIN", "内置账号不可封禁", 403)
        conn.execute(
            "UPDATE users SET status = 'disabled', ban_reason = ?, banned_at = ?, "
            "banned_until = ? WHERE id = ?",
            (reason, now.isoformat(timespec="seconds"), banned_until, user_id),
        )
        conn.execute(
            "UPDATE sessions SET revoked = 1 WHERE user_id = ?", (user_id,)
        )
        updated = conn.execute(
            "SELECT * FROM users WHERE id = ?", (user_id,)
        ).fetchone()
    write_audit(
        admin["id"],
        "user_banned",
        "user",
        user_id,
        {"reason": reason, "days": days, "banned_until": banned_until},
    )
    return {"user": _user_row_to_dict(updated)}


@router.post("/users/{user_id}/unban")
def unban_user(
    user_id: int,
    admin: dict = Depends(require_permission("users")),
):
    """解除封禁并恢复账号为正常状态。"""
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if row is None:
            return error_response("NOT_FOUND", "用户不存在", 404)
        conn.execute(
            "UPDATE users SET status = 'active', ban_reason = NULL, banned_at = NULL, "
            "banned_until = NULL WHERE id = ?",
            (user_id,),
        )
        updated = conn.execute(
            "SELECT * FROM users WHERE id = ?", (user_id,)
        ).fetchone()
    write_audit(admin["id"], "user_unbanned", "user", user_id, {})
    return {"user": _user_row_to_dict(updated)}


@router.get("/settings")
def get_system_settings(
    _admin: dict = Depends(require_permission_view("settings")),
):
    """系统参数：注册/游客开关与每人每日面试上限。"""
    with db_session() as conn:
        return {"items": list_settings(conn)}


@router.put("/settings")
def update_system_settings(
    payload: SettingsRequest,
    admin: dict = Depends(require_permission("settings")),
):
    """保存系统参数，保存后立即对注册、游客与面试创建生效。"""
    with db_session() as conn:
        ok, saved, message = save_settings(conn, payload.values or {})
        if not ok:
            return error_response("INVALID_ARGUMENT", message, 422)
        items = list_settings(conn)
    write_audit(admin["id"], "settings_update", "setting", None, saved)
    return {"items": items}



@router.patch("/users/{user_id}")
def update_user(
    user_id: int,
    payload: UpdateUserRequest,
    admin: dict = Depends(require_permission("users")),
):
    """修改用户状态或角色；禁用时撤销其全部会话。"""
    status = (payload.status or "").strip() or None
    role = (payload.role or "").strip() or None
    if status is None and role is None:
        return error_response("INVALID_ARGUMENT", "status 或 role 至少传一项", 422)
    if status is not None and status not in ("active", "disabled"):
        return error_response("INVALID_ARGUMENT", "status 仅支持 active / disabled", 422)
    if role is not None and role not in ("admin", "candidate"):
        return error_response("INVALID_ARGUMENT", "role 仅支持 admin / candidate", 422)

    with db_session() as conn:
        user = conn.execute(
            "SELECT * FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if user is None:
            return error_response("NOT_FOUND", "用户不存在", 404)

        if role is not None and user_id == admin["id"]:
            return error_response(
                "CANNOT_CHANGE_SELF_ROLE", "不能修改自己的角色", 403
            )

        updates: list[str] = []
        params: list[object] = []
        if status is not None:
            updates.append("status = ?")
            params.append(status)
            # 状态与封禁信息保持一致：启用时清除封禁，禁用时记录默认原因。
            if status == "active":
                updates.extend(
                    ["ban_reason = NULL", "banned_at = NULL", "banned_until = NULL"]
                )
            else:
                updates.extend(["ban_reason = ?", "banned_at = ?"])
                params.extend(
                    ["管理员手动禁用", datetime.now().isoformat(timespec="seconds")]
                )
        if role is not None:
            updates.append("role = ?")
            params.append(role)
            # 同步 RBAC role_id：admin 绑定内置 admin 角色，candidate 置空
            if role == "admin":
                admin_role = conn.execute(
                    "SELECT id FROM roles WHERE code = 'admin'"
                ).fetchone()
                updates.append("role_id = ?")
                params.append(admin_role["id"] if admin_role else None)
            else:
                updates.append("role_id = NULL")
        params.append(user_id)
        conn.execute(
            f"UPDATE users SET {', '.join(updates)} WHERE id = ?", params
        )

        if status == "disabled":
            conn.execute(
                "UPDATE sessions SET revoked = 1 WHERE user_id = ?", (user_id,)
            )

        # 角色/状态变更属于高风险操作，必须落审计。
        write_audit(
            admin["id"],
            "user_update",
            "user",
            user_id,
            {"status": status, "role": role},
            conn=conn,
        )

        row = conn.execute(
            "SELECT * FROM users WHERE id = ?", (user_id,)
        ).fetchone()
    return {"user": _user_row_to_dict(row)}


@router.post("/users/{user_id}/reset-password")
def reset_password(
    user_id: int,
    payload: ResetPasswordRequest,
    admin: dict = Depends(require_permission("users")),
):
    """管理员重置用户密码，并撤销其全部会话（强制重新登录）。"""
    with db_session() as conn:
        user = conn.execute(
            "SELECT id FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if user is None:
            return error_response("NOT_FOUND", "用户不存在", 404)
        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (hash_password(payload.new_password), user_id),
        )
        conn.execute(
            "UPDATE sessions SET revoked = 1 WHERE user_id = ?", (user_id,)
        )
    write_audit(admin["id"], "user_reset_password", "user", user_id, {})
    return Response(status_code=204)


@router.get("/users/{user_id}/interviews")
def list_user_interviews(
    user_id: int,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    _admin: dict = Depends(require_permission_view("users")),
):
    """指定用户的面试列表（管理员视角，不受当前用户过滤）。"""
    with db_session() as conn:
        user = conn.execute(
            "SELECT id FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if user is None:
            return error_response("NOT_FOUND", "用户不存在", 404)

        # 同理：后台列表只收敛状态，不在这里触发 LLM 报告生成。
        _sweep_expired(conn, user_id, generate_reports=False)
        rows = conn.execute(
            "SELECT * FROM interviews WHERE user_id = ? "
            "ORDER BY created_at DESC, id DESC",
            (user_id,),
        ).fetchall()
        items = []
        for row in rows:
            questions = conn.execute(
                "SELECT answer_score FROM questions WHERE interview_id = ?",
                (row["id"],),
            ).fetchall()
            report_row = conn.execute(
                "SELECT id, total_score, hire_verdict FROM reports "
                "WHERE interview_id = ? AND is_current = 1 "
                "ORDER BY id DESC LIMIT 1",
                (row["id"],),
            ).fetchone()
            item = _interview_dict(row)
            item["answered_count"] = _answered_count(questions)
            item["report_id"] = report_row["id"] if report_row else None
            item["total_score"] = report_row["total_score"] if report_row else None
            item["hire_verdict"] = report_row["hire_verdict"] if report_row else None
            items.append(item)

    total = len(items)
    offset = (page - 1) * page_size
    return {
        "items": items[offset : offset + page_size],
        "page": page,
        "page_size": page_size,
        "total": total,
        "total_pages": (total + page_size - 1) // page_size if page_size else 0,
    }
