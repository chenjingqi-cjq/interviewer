"""数据备份与保留策略：启动导出 MySQL 快照、按保留期清理埋点与过期数据。"""

from __future__ import annotations

import os
import shutil
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

from ..db import DATA_DIR, RECORDINGS_DIR, db_session
from ..mysql_client import mysql_config
from .cascade import (
    purge_interviews,
    purge_orphan_recording_files,
    purge_orphan_rows,
    purge_recordings,
)

BACKUP_DIR = DATA_DIR / "backups"
KEEP_BACKUPS = 7
# 原始 PRD 要求保留 6 个月；这里按 spec 收敛为 180 天，两者等价。
AUDIT_RETENTION_DAYS = 180
ANALYTICS_RETENTION_DAYS = 180
# 视频与报告保留期默认值，可在 sys_dicts（dict_type=retention）中配置覆盖。
DEFAULT_VIDEO_RETENTION_DAYS = 30
DEFAULT_REPORT_RETENTION_DAYS = 730
# 定时任务运行记录只用于排障，留 30 天足够回溯最近的异常。
RUN_RETENTION_DAYS = 30


def _retention_days(conn, key: str, default: int) -> int:
    """从 sys_dicts 读取保留天数配置，读不到或非法值回退默认。"""
    row = conn.execute(
        "SELECT value FROM sys_dicts WHERE dict_type = 'retention' AND dict_key = ?",
        (key,),
    ).fetchone()
    if row is None:
        return default
    try:
        days = int(str(row[0]).strip())
    except (TypeError, ValueError):
        return default
    return days if days > 0 else default


def _timestamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def _mysqldump_binary() -> str:
    """mysqldump 可执行文件：优先 MYSQLDUMP_PATH，其次 PATH。"""
    configured = os.environ.get("MYSQLDUMP_PATH", "").strip()
    if configured and Path(configured).exists():
        return configured
    found = shutil.which("mysqldump")
    if not found:
        raise RuntimeError("找不到 mysqldump，请安装 MySQL 客户端工具或配置 MYSQLDUMP_PATH")
    return found


def create_backup() -> Path:
    """用 mysqldump 导出一份可直接 source 恢复的 SQL 快照。

    --single-transaction 让 InnoDB 在一个一致性快照里导出，备份期间不锁表、
    也不会拍到「面试已提交但报告还没写完」这类跨语句的中间状态。
    """
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    target = BACKUP_DIR / f"app-{_timestamp()}.sql"
    config = mysql_config()
    command = [
        _mysqldump_binary(),
        # --no-defaults：不吃本机任何 my.ini，否则 [client] 里的默认口令会盖掉本次连接。
        "--no-defaults",
        f"--host={config['host']}",
        f"--port={config['port']}",
        f"--user={config['user']}",
        # --no-tablespaces：跳过 information_schema.FILES，应用账号没有 PROCESS 权限。
        "--no-tablespaces",
        "--single-transaction",
        "--routines",
        "--default-character-set=utf8mb4",
        config["database"],
    ]
    # 口令走 MYSQL_PWD，不拼进命令行，免得在进程列表里露出来。
    env = {**os.environ, "MYSQL_PWD": config["password"]}
    with target.open("wb") as handle:
        result = subprocess.run(
            command, stdout=handle, stderr=subprocess.PIPE, env=env, timeout=600
        )
    if result.returncode != 0:
        target.unlink(missing_ok=True)
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"数据库备份失败: {detail[-200:]}")
    # 完整性校验：mysqldump 只在全部导出成功后写这一行收尾注释。
    with target.open("rb") as handle:
        handle.seek(max(0, handle.seek(0, os.SEEK_END) - 200))
        tail = handle.read().decode("utf-8", errors="replace")
    if "Dump completed" not in tail:
        target.unlink(missing_ok=True)
        raise RuntimeError("数据库备份不完整，已丢弃")
    return target


def prune_backups(keep: int = KEEP_BACKUPS) -> None:
    """按修改时间保留最近 keep 份备份。"""
    if not BACKUP_DIR.exists():
        return
    files = sorted(
        BACKUP_DIR.glob("app-*.sql"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    for path in files[keep:]:
        try:
            path.unlink()
        except OSError:
            continue


def backup_db() -> Path:
    """启动备份：生成一份新备份并保留最近 7 份。"""
    path = create_backup()
    prune_backups()
    return path


# 上传进程在 write 与 replace 之间崩溃会留下 .tmp 残片，按 mtime 兜底清掉。
RECORDING_TMP_MAX_AGE = timedelta(hours=6)


def _sweep_recording_tmp(now: datetime) -> int:
    count = 0
    for tmp in RECORDINGS_DIR.rglob("*.tmp.*"):
        try:
            if tmp.is_file() and (
                datetime.fromtimestamp(tmp.stat().st_mtime) < now - RECORDING_TMP_MAX_AGE
            ):
                tmp.unlink(missing_ok=True)
                count += 1
        except OSError:
            pass
    return count


def _purge_user(conn, user_id: int) -> None:
    """物理删除已到期注销用户及其全部关联数据。"""
    interview_ids = [
        row[0]
        for row in conn.execute(
            "SELECT id FROM interviews WHERE user_id = ?", (user_id,)
        ).fetchall()
    ]
    purge_interviews(conn, interview_ids)

    resume_ids = [
        row[0]
        for row in conn.execute(
            "SELECT id FROM resumes WHERE user_id = ?", (user_id,)
        ).fetchall()
    ]
    if resume_ids:
        placeholders = ",".join("?" for _ in resume_ids)
        conn.execute(
            f"DELETE FROM screenings WHERE resume_id IN ({placeholders})",
            resume_ids,
        )
        conn.execute(
            f"DELETE FROM resume_analysis WHERE resume_id IN ({placeholders})",
            resume_ids,
        )
    batch_ids = [
        row[0]
        for row in conn.execute(
            "SELECT id FROM batches WHERE user_id = ?", (user_id,)
        ).fetchall()
    ]
    if batch_ids:
        placeholders = ",".join("?" for _ in batch_ids)
        conn.execute(
            f"DELETE FROM batch_items WHERE batch_id IN ({placeholders})", batch_ids
        )

    # 用户创建的班级：连同其他成员的成员关系一起删除，避免留下无主班级。
    class_ids = [
        row[0]
        for row in conn.execute(
            "SELECT id FROM classes WHERE owner_id = ?", (user_id,)
        ).fetchall()
    ]
    if class_ids:
        placeholders = ",".join("?" for _ in class_ids)
        conn.execute(
            f"DELETE FROM class_members WHERE class_id IN ({placeholders})",
            class_ids,
        )
        conn.execute("DELETE FROM classes WHERE owner_id = ?", (user_id,))

    # 录像：先删磁盘文件，再删元数据。
    purge_recordings(conn, "user_id = ?", (user_id,))
    for table in (
        "screenings",
        "resume_analysis",
        "resumes",
        "batches",
        "job_templates",
        "feedback",
        "notifications",
        "sessions",
        "oauth_tickets",
        "analytics_events",
        "audit_logs",
        "user_consents",
        "wrong_questions",
        "user_agent_memory",
        "push_subscriptions",
        "question_feedback",
        "class_members",
    ):
        conn.execute(f"DELETE FROM {table} WHERE user_id = ?", (user_id,))
    conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
    # 目录里已无文件才删得掉，正好用来清理注销用户留下的空目录。
    try:
        (RECORDINGS_DIR / str(user_id)).rmdir()
    except OSError:
        pass


def cleanup() -> dict:
    """启动清理：过期埋点与审计日志、失效会话与验证码、旧任务记录、孤儿数据、到期注销用户。"""
    now = datetime.now()
    analytics_cutoff = (
        now - timedelta(days=ANALYTICS_RETENTION_DAYS)
    ).isoformat(timespec="seconds")
    audit_cutoff = (now - timedelta(days=AUDIT_RETENTION_DAYS)).isoformat(
        timespec="seconds"
    )
    pending_cutoff = now.isoformat(timespec="seconds")
    with db_session() as conn:
        # 保留期配置化：video/report 天数读取 sys_dicts（dict_type=retention）。
        video_days = _retention_days(conn, "video_days", DEFAULT_VIDEO_RETENTION_DAYS)
        report_days = _retention_days(
            conn, "report_days", DEFAULT_REPORT_RETENTION_DAYS
        )
        report_cutoff = (now - timedelta(days=report_days)).isoformat(
            timespec="seconds"
        )
        reports_deleted = conn.execute(
            "DELETE FROM reports WHERE is_current = 0 AND created_at < ?",
            (report_cutoff,),
        ).rowcount
        analytics_deleted = conn.execute(
            "DELETE FROM analytics_events WHERE created_at < ?",
            (analytics_cutoff,),
        ).rowcount
        audit_deleted = conn.execute(
            "DELETE FROM audit_logs WHERE created_at < ?",
            (audit_cutoff,),
        ).rowcount
        # 过期录像：按 video_days 删除磁盘文件与元数据。
        video_cutoff = (now - timedelta(days=video_days)).isoformat(timespec="seconds")
        recordings_deleted = purge_recordings(conn, "created_at < ?", (video_cutoff,))
        # 会话与短信验证码都是用后即弃的凭证：已撤销、已用过或已过期的留在库里
        # 既不能再用，也不该继续留着 token 和手机号。
        sessions_deleted = conn.execute(
            "DELETE FROM sessions WHERE revoked = 1 OR expires_at < ?",
            (pending_cutoff,),
        ).rowcount
        codes_deleted = conn.execute(
            "DELETE FROM login_codes WHERE used = 1 OR expires_at < ?",
            (pending_cutoff,),
        ).rowcount
        # 微信 OAuth 的 state/ticket 都是短期一次性凭证，过期后不能无限留在库里。
        oauth_cutoff = (now - timedelta(days=1)).isoformat(timespec="seconds")
        oauth_states_deleted = conn.execute(
            "DELETE FROM oauth_states WHERE used = 1 OR created_at < ?",
            (oauth_cutoff,),
        ).rowcount
        oauth_tickets_deleted = conn.execute(
            "DELETE FROM oauth_tickets WHERE used = 1 OR created_at < ?",
            (oauth_cutoff,),
        ).rowcount
        run_cutoff = (now - timedelta(days=RUN_RETENTION_DAYS)).isoformat(
            timespec="seconds"
        )
        runs_deleted = conn.execute(
            "DELETE FROM job_runs WHERE started_at < ?", (run_cutoff,)
        ).rowcount
        # 级联删除中途崩溃会留下「父记录已不存在」的子表行与磁盘文件：
        # 任何接口都读不到，却还在替用户保存数据，所以每次清理都补删一遍。
        orphan_rows = purge_orphan_rows(conn)
        orphan_files = purge_orphan_recording_files(conn, now)
        expired_users = [
            row[0]
            for row in conn.execute(
                "SELECT id FROM users WHERE status = 'pending_delete' "
                "AND delete_at IS NOT NULL AND delete_at < ?",
                (pending_cutoff,),
            ).fetchall()
        ]
        for user_id in expired_users:
            _purge_user(conn, int(user_id))
    tmp_deleted = _sweep_recording_tmp(now)
    return {
        "analytics_deleted": analytics_deleted,
        "audit_deleted": audit_deleted,
        "reports_deleted": reports_deleted,
        "recordings_deleted": recordings_deleted,
        "recording_tmp_deleted": tmp_deleted,
        "sessions_deleted": sessions_deleted,
        "codes_deleted": codes_deleted,
        "oauth_states_deleted": oauth_states_deleted,
        "oauth_tickets_deleted": oauth_tickets_deleted,
        "runs_deleted": runs_deleted,
        "orphan_rows_deleted": orphan_rows,
        "orphan_files_deleted": orphan_files,
        "report_days": report_days,
        "video_days": video_days,
        "users_deleted": len(expired_users),
    }
