"""一次性迁移脚本：把旧的 SQLite 库（backend/data/app.db）整库搬进 MySQL。

用法（在 backend 目录下）：
    PYTHONPATH=. python -B migrate_from_sqlite.py            # 迁移
    PYTHONPATH=. python -B migrate_from_sqlite.py --dry-run  # 只比对行数

保留主键 id 是硬要求：题库内部 id 用 10000 + question_bank_items.id 参与抽题与
跨场次去重，重新编号会让既有面试的题库溯源全部对不上。
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app import mysql_client  # noqa: E402
from app.db import DATA_DIR, init_db  # noqa: E402

SQLITE_PATH = DATA_DIR / "app.db"
BATCH = 500


def _mysql_columns(conn, table: str) -> list[str]:
    return [
        row[0]
        for row in conn.execute(
            "SELECT COLUMN_NAME FROM information_schema.COLUMNS "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = ? "
            "ORDER BY ORDINAL_POSITION",
            (table,),
        ).fetchall()
    ]


def _copy_table(source, target, table: str, dry_run: bool) -> tuple[int, int, list[str], list[str]]:
    columns = _mysql_columns(target, table)
    sqlite_columns = [
        row[1] for row in source.execute(f"PRAGMA table_info({table})").fetchall()
    ]
    usable = [column for column in columns if column in sqlite_columns]
    source_only = sorted(set(sqlite_columns) - set(usable))
    target_only = sorted(set(columns) - set(sqlite_columns))
    quoted = ", ".join(f"`{column}`" for column in usable)
    rows = [
        tuple(row)
        for row in source.execute(f"SELECT {quoted} FROM `{table}`").fetchall()  # noqa: S608
    ]
    before = int(target.execute(f"SELECT COUNT(*) FROM `{table}`").fetchone()[0])  # noqa: S608
    if dry_run or not rows:
        return len(rows), before, source_only, target_only

    placeholders = ", ".join(["?"] * len(usable))
    # REPLACE 而不是 INSERT：init_db 会先播种内置角色/维度，同 id 的行要以源库为准；
    # 中途失败后重跑也不会因为主键冲突卡住。
    statement = f"REPLACE INTO `{table}` ({quoted}) VALUES ({placeholders})"  # noqa: S608
    for start in range(0, len(rows), BATCH):
        target.executemany(statement, rows[start : start + BATCH])
    if "id" in usable:
        # 显式写过 id 后要把自增起点推到最大值之后，否则新插入会撞主键。
        max_id = max(int(row[usable.index("id")] or 0) for row in rows)
        target.execute(f"ALTER TABLE `{table}` AUTO_INCREMENT = {max_id + 1}")  # noqa: S608
    target.commit()
    return (
        len(rows),
        int(target.execute(f"SELECT COUNT(*) FROM `{table}`").fetchone()[0]),
        source_only,
        target_only,
    )


def migrate(dry_run: bool = False) -> int:
    if not SQLITE_PATH.exists():
        raise SystemExit(f"找不到源库：{SQLITE_PATH}")
    if not dry_run:
        init_db()

    source = sqlite3.connect(SQLITE_PATH)
    target = mysql_client.connect()
    mismatched = []
    try:
        tables = [
            row[0]
            for row in source.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
        ]
        mysql_tables = set(mysql_client.table_names())
        for table in tables:
            if table not in mysql_tables:
                print(f"skip  {table}: MySQL 侧没有这张表")
                continue
            copied, total, source_only, target_only = _copy_table(
                source, target, table, dry_run
            )
            label = "dry " if dry_run else "copy"
            notes = []
            if source_only:
                notes.append("源库多出列 " + ",".join(source_only))
            if target_only:
                notes.append("MySQL 新增列走默认值 " + ",".join(target_only))
            note = ("（" + "；".join(notes) + "）") if notes else ""
            print(f"{label}  {table}: 源={copied} MySQL现有={total}{note}")
            if not dry_run and copied and total < copied:
                mismatched.append(table)
        target.commit()
    finally:
        target.close()
        source.close()
    print("mismatched=", mismatched or "none")
    return 1 if mismatched else 0


if __name__ == "__main__":
    raise SystemExit(migrate(dry_run="--dry-run" in sys.argv))
