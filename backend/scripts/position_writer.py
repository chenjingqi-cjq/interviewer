"""通用岗位写入器：插入某行业全量岗位（按标题去重），并校验质量。

供 fill_<domain>.py 调用：
    from position_writer import run
    run("semiconductor", "半导体", COMPANIES, JOBS)  # 自动支持 --dry-run

行为：
- 读取 DB 现有 title，跳过重复；
- 插入新增项，JD/技能用中性模板生成；
- 支持命令行 --dry-run（回滚）；
- 写入后校验：岗位数、重复标题数、JD/技能为空数，打印结果。
"""
from __future__ import annotations
import os

import argparse
import json
from datetime import datetime

import pymysql

DB_CONFIG = dict(
    host="127.0.0.1",
    port=3306,
    user="teae",
    password=os.environ.get("MYSQL_PASSWORD", ""),
    database="teae",
    charset="utf8mb4",
    cursorclass=pymysql.cursors.DictCursor,
)

INSERT_SQL = (
    "INSERT INTO positions "
    "(title, company, industry, city, education, experience, jd_text, skills_json, "
    "domain, status, created_at, updated_at) "
    "VALUES (%s, %s, %s, '全国', %s, '3-5年', %s, %s, %s, 'active', %s, %s)"
)


def _build_jd(industry: str, title: str, skills: list[str]) -> str:
    skill_text = "、".join(skills)
    return (
        f"负责{industry}行业{title}相关工作，核心工作围绕{skill_text}展开；"
        f"参与方案制定、执行落地与效果复盘。任职要求：熟悉{skill_text}，"
        f"具备良好的沟通协作与问题解决能力。"
    )


def run(domain: str, industry: str, companies: list[str],
        jobs: list[tuple]) -> None:
    """jobs 每项为 (title, skills) 或 (title, skills, education)。

    第三项可选：缺省仍写入「本科」，需要大专/中专岗位时显式传入学历。
    """
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    conn = pymysql.connect(**DB_CONFIG)
    conn.begin()
    try:
        with conn.cursor() as cur:
            cur.execute(f"SELECT title FROM positions WHERE domain='{domain}' AND status='active'")
            existing = {row["title"] for row in cur.fetchall()}
            before = len(existing)

            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            inserted = 0
            skipped = []
            for idx, job in enumerate(jobs):
                title, skills = job[0], job[1]
                education = job[2] if len(job) > 2 else "本科"
                if title in existing:
                    skipped.append(title)
                    continue
                company = companies[idx % len(companies)]
                cur.execute(
                    INSERT_SQL,
                    (
                        title, company, industry, education,
                        _build_jd(industry, title, skills),
                        json.dumps(skills, ensure_ascii=False),
                        domain, now, now,
                    ),
                )
                existing.add(title)
                inserted += 1

            if skipped:
                print(f"== [{domain}] 标题重复被跳过 {len(skipped)} 个 ==")
                for t in skipped[:20]:
                    print(f"  [SKIP] {t}")

            print(f"\n[{domain}] 新增 {inserted} 个（写入前 {before} 个）")

            if args.dry_run:
                conn.rollback()
                print("[DRY-RUN] 已回滚")
            else:
                conn.commit()
                print("[OK] 已提交")

            # 质量校验
            cur.execute(f"SELECT COUNT(*) AS p FROM positions WHERE domain='{domain}' AND status='active'")
            total = cur.fetchone()["p"]
            cur.execute(
                f"SELECT COUNT(*) AS c FROM (SELECT title FROM positions WHERE domain='{domain}' "
                "AND status='active' GROUP BY title HAVING COUNT(*) > 1) t"
            )
            dup = cur.fetchone()["c"]
            cur.execute(
                f"SELECT COUNT(*) AS p FROM positions WHERE domain='{domain}' AND status='active' "
                "AND (jd_text IS NULL OR jd_text='' OR skills_json IS NULL OR skills_json='')"
            )
            empty = cur.fetchone()["p"]
            print(f"[{domain}] 当前岗位 {total}，重复标题 {dup}，JD/技能空 {empty}")
            cur.execute("SELECT COUNT(*) AS p FROM positions WHERE status='active'")
            print(f"全库当前岗位数：{cur.fetchone()['p']}")
    except Exception as exc:
        conn.rollback()
        print(f"[ERROR] 已回滚: {exc}")
        raise
    finally:
        conn.close()
