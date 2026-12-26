"""轻量班级 / 训练营：成员管理与班级报告（老师只读）。"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from ..db import db_session, loads
from ..models import error_response
from .auth import current_user

router = APIRouter(prefix="/api/classes", tags=["classes"])

# 邀请码只用于“学生主动加入班级”，不泄露班级数据；密钥走环境变量。
# 未设置 CLASS_JOIN_SECRET 时，使用仅当前进程有效的随机值（重启后旧邀请码失效）。
_JOIN_SECRET = (os.environ.get("CLASS_JOIN_SECRET") or "").strip() or secrets.token_hex(32)
_JOIN_RE = re.compile(r"^(\d{1,10})-([0-9a-f]{8})$")


class ClassCreate(BaseModel):
    name: str = ""


class ClassJoin(BaseModel):
    code: str = ""


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _join_code(class_id: int) -> str:
    digest = hmac.new(
        _JOIN_SECRET.encode("utf-8"), str(class_id).encode("utf-8"), hashlib.sha256
    ).hexdigest()[:8]
    return f"{class_id}-{digest}"


def _parse_join_code(code: str) -> int | None:
    match = _JOIN_RE.fullmatch((code or "").strip().lower())
    if not match:
        return None
    class_id = int(match.group(1))
    expected = _join_code(class_id)
    return class_id if hmac.compare_digest(expected, f"{class_id}-{match.group(2)}") else None


def _class_owned(conn, class_id: int, user: dict):
    row = conn.execute(
        "SELECT * FROM classes WHERE id = ? AND owner_id = ?",
        (class_id, user["id"]),
    ).fetchone()
    return row


@router.get("")
def list_classes(user: dict = Depends(current_user)):
    with db_session() as conn:
        rows = conn.execute(
            "SELECT c.*, "
            "(SELECT COUNT(*) FROM class_members m WHERE m.class_id = c.id) AS member_count "
            "FROM classes c WHERE c.owner_id = ? ORDER BY c.id DESC",
            (user["id"],),
        ).fetchall()
    return {
        "items": [
            {
                "id": int(row["id"]),
                "name": row["name"],
                "member_count": int(row["member_count"] or 0),
                "created_at": row["created_at"],
            }
            for row in rows
        ]
    }


@router.post("")
def create_class(payload: ClassCreate, user: dict = Depends(current_user)):
    name = (payload.name or "").strip()[:128]
    if not name:
        return error_response("INVALID_ARGUMENT", "请填写班级名称", 422)
    with db_session() as conn:
        cursor = conn.execute(
            "INSERT INTO classes (name, owner_id, created_at) VALUES (?, ?, ?)",
            (name, user["id"], _now()),
        )
        class_id = int(cursor.lastrowid)
    return {"id": class_id, "name": name, "member_count": 0}


@router.get("/{class_id}")
def class_detail(class_id: int, user: dict = Depends(current_user)):
    with db_session() as conn:
        row = _class_owned(conn, class_id, user)
        if not row:
            return error_response("NOT_FOUND", "班级不存在", 404)
        members = conn.execute(
            "SELECT m.created_at AS joined_at, u.id, u.username, u.nickname "
            "FROM class_members m JOIN users u ON u.id = m.user_id "
            "WHERE m.class_id = ? ORDER BY m.id DESC",
            (class_id,),
        ).fetchall()
    return {
        "id": int(row["id"]),
        "name": row["name"],
        "created_at": row["created_at"],
        "join_code": _join_code(int(row["id"])),
        "members": [
            {
                "id": int(item["id"]),
                "username": item["username"],
                "nickname": item["nickname"] or item["username"],
                "joined_at": item["joined_at"],
            }
            for item in members
        ],
    }


@router.post("/join")
def join_class(payload: ClassJoin, user: dict = Depends(current_user)):
    """学生凭邀请码主动加入班级：只暴露本人数据给班级创建者，避免按用户名拉人。"""
    class_id = _parse_join_code(payload.code)
    if class_id is None:
        return error_response("INVALID_CODE", "邀请码无效，请向班级创建者确认", 422)
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM classes WHERE id = ?", (class_id,)
        ).fetchone()
        if row is None:
            return error_response("INVALID_CODE", "邀请码无效，请向班级创建者确认", 422)
        if int(row["owner_id"]) == int(user["id"]):
            return {"id": class_id, "name": row["name"], "already_member": True}
        exists = conn.execute(
            "SELECT 1 FROM class_members WHERE class_id = ? AND user_id = ?",
            (class_id, user["id"]),
        ).fetchone()
        if exists is None:
            conn.execute(
                "INSERT INTO class_members (class_id, user_id, created_at) VALUES (?, ?, ?)",
                (class_id, user["id"], _now()),
            )
    return {"id": class_id, "name": row["name"], "already_member": exists is not None}


@router.delete("/{class_id}/members/{member_id}")
def remove_member(class_id: int, member_id: int, user: dict = Depends(current_user)):
    with db_session() as conn:
        row = _class_owned(conn, class_id, user)
        if not row:
            return error_response("NOT_FOUND", "班级不存在", 404)
        conn.execute(
            "DELETE FROM class_members WHERE class_id = ? AND user_id = ?",
            (class_id, member_id),
        )
    return {"ok": True}


@router.get("/{class_id}/report")
def class_report(class_id: int, user: dict = Depends(current_user)):
    """班级报告：出勤/完成率、平均分、薄弱技能 Top5，老师只读。"""
    with db_session() as conn:
        row = _class_owned(conn, class_id, user)
        if not row:
            return error_response("NOT_FOUND", "班级不存在", 404)
        members = conn.execute(
            "SELECT u.id, u.username, u.nickname FROM class_members m "
            "JOIN users u ON u.id = m.user_id WHERE m.class_id = ? ORDER BY m.id DESC",
            (class_id,),
        ).fetchall()
        member_rows = []
        scores = []
        completed_members = 0
        total_interviews = 0
        for member in members:
            stats = conn.execute(
                "SELECT COUNT(*) AS total, MAX(finished_at) AS last_at FROM interviews "
                "WHERE user_id = ? AND status = 'finished'",
                (member["id"],),
            ).fetchone()
            avg = conn.execute(
                "SELECT AVG(r.total_score) AS avg_score FROM reports r "
                "JOIN interviews i ON i.id = r.interview_id "
                "WHERE i.user_id = ? AND i.status = 'finished' AND r.is_current = 1",
                (member["id"],),
            ).fetchone()
            avg_score = round(float(avg["avg_score"]), 1) if avg and avg["avg_score"] is not None else None
            total = int(stats["total"] or 0)
            total_interviews += total
            if total:
                completed_members += 1
            if avg_score is not None:
                scores.append(avg_score)
            member_rows.append(
                {
                    "id": int(member["id"]),
                    "username": member["username"],
                    "nickname": member["nickname"] or member["username"],
                    "interviews": total,
                    "avg_score": avg_score,
                    "last_at": stats["last_at"],
                }
            )
        weak_rows = conn.execute(
            "SELECT skill_tags_json FROM wrong_questions w JOIN class_members m "
            "ON m.user_id = w.user_id WHERE m.class_id = ? AND w.status = 'open'",
            (class_id,),
        ).fetchall()
    counts: dict[str, int] = {}
    for item in weak_rows:
        tags = loads(item["skill_tags_json"], []) or []
        name = str(tags[0] if tags else "").strip()
        if name:
            counts[name] = counts.get(name, 0) + 1
    weak_skills = [
        {"name": name, "count": count}
        for name, count in sorted(counts.items(), key=lambda pair: -pair[1])[:5]
    ]
    return {
        "class": {"id": int(row["id"]), "name": row["name"]},
        "members": member_rows,
        "summary": {
            "members": len(members),
            "completed_members": completed_members,
            "completion_rate": round(100 * completed_members / len(members), 1) if members else 0,
            "interviews": total_interviews,
            "avg_score": round(sum(scores) / len(scores), 1) if scores else None,
            "weak_skills": weak_skills,
        },
    }
