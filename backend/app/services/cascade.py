"""面试/录像的级联删除：所有删除路径共用一份清单，避免各处漏表留下孤儿行。"""

from __future__ import annotations

from datetime import datetime, timedelta

from ..db import RECORDINGS_DIR, recording_file

# 以 interview_id 挂在面试下面的子表；删面试必须一起删，否则永远读不到又占着数据。
INTERVIEW_CHILD_TABLES = (
    "questions",
    "reports",
    "report_feedback",
    "training_plans",
    "shares",
    "ai_call_logs",
    "interview_agent_traces",
    "question_feedback",
)
# 孤儿录像的宽限期：上传落盘与写元数据之间、以及进程崩溃后重启之间都要留时间。
ORPHAN_FILE_GRACE = timedelta(hours=6)


def _placeholders(values) -> str:
    return ",".join("?" for _ in values)


def purge_recordings(conn, where_sql: str, params: tuple) -> int:
    """删除满足条件的录像：先删磁盘文件，再删元数据，返回删除条数。"""
    rows = conn.execute(
        f"SELECT file_path FROM recordings WHERE {where_sql}", params
    ).fetchall()
    for row in rows:
        try:
            recording_file(row["file_path"]).unlink(missing_ok=True)
        except OSError:
            pass
    if rows:
        conn.execute(f"DELETE FROM recordings WHERE {where_sql}", params)
    return len(rows)


def purge_interviews(conn, interview_ids) -> int:
    """删除这些面试及其全部下游数据（含录像文件与指向它们的站内通知）。"""
    ids = [int(i) for i in interview_ids if i is not None]
    if not ids:
        return 0
    placeholders = _placeholders(ids)
    for table in INTERVIEW_CHILD_TABLES:
        conn.execute(
            f"DELETE FROM {table} WHERE interview_id IN ({placeholders})", ids
        )
    for interview_id in ids:
        conn.execute(
            "DELETE FROM notifications WHERE link LIKE ?", (f"%/{interview_id}",)
        )
    conn.execute(
        f"UPDATE wrong_questions SET source_interview_id = NULL "
        f"WHERE source_interview_id IN ({placeholders})",
        ids,
    )
    purge_recordings(conn, f"interview_id IN ({placeholders})", tuple(ids))
    conn.execute(f"DELETE FROM interviews WHERE id IN ({placeholders})", ids)
    return len(ids)


def purge_orphan_rows(conn) -> int:
    """删除父面试已不存在的子表行：只有级联中途崩溃才会产生，任何接口都读不到。"""
    total = 0
    for table in INTERVIEW_CHILD_TABLES + ("recordings",):
        total += conn.execute(
            f"DELETE FROM {table} WHERE interview_id IS NOT NULL "
            f"AND NOT EXISTS (SELECT 1 FROM interviews i WHERE i.id = {table}.interview_id)"
        ).rowcount
    return total


def purge_orphan_recording_files(conn, now: datetime) -> int:
    """删除没有元数据行的录像文件：上传中断或手工删库都会留下这类文件。

    上传是先落盘、后提交元数据，所以刚写入的文件要留足缓冲期，否则会把
    正在进行的那次上传当成孤儿删掉；`.tmp.` 残片由保留策略单独兜底清理。
    """
    if not RECORDINGS_DIR.exists():
        return 0
    listed = set()
    for row in conn.execute("SELECT file_path FROM recordings").fetchall():
        stored = str(row["file_path"]).replace("\\", "/")
        listed.add(stored)
        # 库里曾存过绝对路径，再按「用户目录/文件名」收一级，避免误删已有录像。
        listed.add("/".join(stored.rsplit("/", 2)[-2:]))
    count = 0
    for path in RECORDINGS_DIR.rglob("*"):
        try:
            if not path.is_file() or ".tmp." in path.name:
                continue
            relative = path.relative_to(RECORDINGS_DIR).as_posix()
            if relative in listed:
                continue
            if datetime.fromtimestamp(path.stat().st_mtime) >= now - ORPHAN_FILE_GRACE:
                continue
            path.unlink(missing_ok=True)
            count += 1
        except OSError:
            pass
    return count
