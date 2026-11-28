"""按「行业全量岗位目录」补充岗位。

数据来源：catalog_part1.py / catalog_part2.py / catalog_part3.py
用法：python expand_catalog.py [--dry-run]
"""
from __future__ import annotations
import os

import argparse
import json
from datetime import datetime

import pymysql

from catalog_part1 import CATALOG_PART1
from catalog_part2 import CATALOG_PART2
from catalog_part3 import CATALOG_PART3

DB_CONFIG = dict(
    host="127.0.0.1",
    port=3306,
    user="teae",
    password=os.environ.get("MYSQL_PASSWORD", ""),
    database="teae",
    charset="utf8mb4",
    cursorclass=pymysql.cursors.DictCursor,
)

CATALOG = {**CATALOG_PART1, **CATALOG_PART2, **CATALOG_PART3}

INSERT_SQL = (
    "INSERT INTO positions "
    "(title, company, industry, city, education, experience, jd_text, skills_json, "
    "domain, status, created_at, updated_at) "
    "VALUES (%s, %s, %s, '全国', '本科', '3-5年', %s, %s, %s, 'active', %s, %s)"
)


def build_jd(profile: dict, title: str, skills: list[str]) -> str:
    skill_text = "、".join(skills)
    return (
        f"负责{profile['industry']}行业{title}相关工作，核心工作围绕{skill_text}展开；"
        f"参与方案制定、执行落地与效果复盘。任职要求：熟悉{skill_text}，"
        f"具备良好的沟通协作与问题解决能力。"
    )


def refresh_jd(cur) -> int:
    """按最新中性模板刷新本目录内岗位的 JD。"""
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    updated = 0
    for domain, profile in CATALOG.items():
        for title, skills in profile["jobs"]:
            cur.execute(
                "UPDATE positions SET jd_text=%s, updated_at=%s WHERE title=%s AND status='active'",
                (build_jd(profile, title, skills), now, title),
            )
            updated += cur.rowcount
    return updated


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--refresh-jd", action="store_true", help="只刷新目录内岗位的 JD")
    args = parser.parse_args()

    conn = pymysql.connect(**DB_CONFIG)
    conn.begin()
    try:
        with conn.cursor() as cur:
            if args.refresh_jd:
                updated = refresh_jd(cur)
                print(f"已刷新 {updated} 个岗位的 JD")
                if args.dry_run:
                    conn.rollback()
                    print("[DRY-RUN] 已回滚")
                else:
                    conn.commit()
                    print("[OK] 已提交")
                return
            cur.execute("SELECT title FROM positions WHERE status='active'")
            existing = {row["title"] for row in cur.fetchall()}
            before = len(existing)

            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            inserted = 0
            skipped = []
            per_domain = {}

            for domain, profile in CATALOG.items():
                jobs = profile["jobs"]
                companies = profile["companies"]
                added_here = 0
                for idx, (title, skills) in enumerate(jobs):
                    if title in existing:
                        skipped.append(f"{domain}/{title}")
                        continue
                    company = companies[idx % len(companies)]
                    cur.execute(
                        INSERT_SQL,
                        (
                            title,
                            company,
                            profile["industry"],
                            build_jd(profile, title, skills),
                            json.dumps(skills, ensure_ascii=False),
                            domain,
                            now,
                            now,
                        ),
                    )
                    existing.add(title)
                    inserted += 1
                    added_here += 1
                per_domain[domain] = added_here

            print("== 各行业新增岗位数 ==")
            for domain, count in per_domain.items():
                print(f"  {domain:24s} +{count}")

            if skipped:
                print("\n== 标题重复被跳过 ==")
                for item in skipped:
                    print(f"  [SKIP] {item}")

            print(f"\n新增岗位 {inserted} 个（写入前 {before} 个）")

            if args.dry_run:
                conn.rollback()
                print("[DRY-RUN] 已回滚")
            else:
                conn.commit()
                print("[OK] 已提交")

            cur.execute(
                "SELECT COUNT(DISTINCT domain) AS d, COUNT(*) AS p FROM positions WHERE status='active'"
            )
            row = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS q FROM question_bank_items WHERE status='approved'")
            q = cur.fetchone()["q"]
            print(f"\n当前：domains={row['d']}  positions={row['p']}  questions={q}")
    except Exception as exc:
        conn.rollback()
        print(f"[ERROR] 已回滚: {exc}")
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    main()
