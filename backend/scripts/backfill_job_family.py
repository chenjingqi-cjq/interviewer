"""题库岗位族回填：按题干与技能标签推断 job_family。

用法：
    python scripts/backfill_job_family.py --dry-run
    python scripts/backfill_job_family.py
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.db import db_session, loads  # noqa: E402
from app.services.question_bank import job_family_of  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="回填题库岗位族")
    parser.add_argument("--dry-run", action="store_true", help="只统计不写库")
    args = parser.parse_args()

    total = 0
    filled = 0
    with db_session() as conn:
        rows = conn.execute(
            "SELECT id, text, skill_tags_json FROM question_bank_items "
            "WHERE job_family = '' OR job_family IS NULL"
        ).fetchall()
        total = len(rows)
        for row in rows:
            tags = " ".join(str(tag) for tag in (loads(row["skill_tags_json"], []) or []))
            family = job_family_of(f"{row['text'] or ''} {tags}")
            if not family:
                continue
            filled += 1
            if not args.dry_run:
                conn.execute(
                    "UPDATE question_bank_items SET job_family = ?, updated_at = ? WHERE id = ?",
                    (family, datetime.now().isoformat(timespec="seconds"), row["id"]),
                )
        # 行业字段先按既有 domain（本身就是行业维度）回填，运营可在后台校正。
        pending_industry = conn.execute(
            "SELECT COUNT(*) FROM question_bank_items "
            "WHERE (industry = '' OR industry IS NULL) AND domain <> ''"
        ).fetchone()[0]
        if not args.dry_run and pending_industry:
            conn.execute(
                "UPDATE question_bank_items SET industry = domain, updated_at = ? "
                "WHERE (industry = '' OR industry IS NULL) AND domain <> ''",
                (datetime.now().isoformat(timespec="seconds"),),
            )
    print(f"待回填 {total} 条，可识别 {filled} 条{'（未写库）' if args.dry_run else ''}")
    print(f"行业待回填 {pending_industry} 条{'（未写库）' if args.dry_run else '，已按 domain 回填'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
