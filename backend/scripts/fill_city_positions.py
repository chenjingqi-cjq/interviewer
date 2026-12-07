"""按城市补齐岗位库，并统一历史数据的经验/城市写法。

背景：现有 3578 个岗位里约 98% 是「全国 + 本科 + 3-5年」，按城市/学历/经验筛选后
只剩个位数。本脚本：
  1) 统一经验写法（去掉「3-5 年」里的空格），修正「在读硕士」「城市=不限」等脏值；
  2) 以现有岗位标题为模板，为各城市生成岗位，覆盖大专/硕士与 1-3年/2-4年/不限经验。

用法：python fill_city_positions.py [--dry-run]
幂等：以 (title, city) 判重，重复执行不会重复插入。
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import db_session  # noqa: E402

# 重点城市给足量，其他主要城市做基础覆盖。
CITY_QUOTA = {
    "北京": 90,
    "上海": 90,
    "杭州": 90,
    "深圳": 90,
    "成都": 90,
    "广州": 90,
    "武汉": 45,
    "南京": 45,
    "西安": 45,
    "苏州": 45,
    "天津": 45,
    "重庆": 45,
    "长沙": 45,
    "郑州": 45,
    "青岛": 45,
    "合肥": 45,
    "宁波": 45,
    "厦门": 45,
    "福州": 45,
    "济南": 45,
}

COMPANY_SUFFIX = [
    "云启科技",
    "数联智能",
    "星河网络",
    "晨光信息技术",
    "远航数据",
    "博远软件",
    "智联科技",
    "新程网络",
    "天工智能",
    "汇智信息",
]

SENIOR_WORDS = ("总监", "CTO", "经理", "架构师", "专家", "负责人", "主管")
JUNIOR_WORDS = ("助理", "专员", "实习生", "见习", "初级")
HIGH_TECH_WORDS = (
    "算法",
    "机器学习",
    "数据科学",
    "研究",
    "科学家",
    "图形学",
    "编译器",
    "操作系统",
    "FPGA",
    "机器人",
)

EDUCATION_CYCLE = ["本科", "本科", "本科", "大专", "本科", "硕士", "本科", "大专", "本科", "本科"]
EXPERIENCE_CYCLE = ["3-5年", "1-3年", "3-5年", "2-4年", "1-3年", "3-5年", "2-4年", "不限", "1-3年", "5年以上"]


def classify(title: str) -> str:
    if any(word in title for word in SENIOR_WORDS):
        return "senior"
    if any(word in title for word in JUNIOR_WORDS):
        return "junior"
    if any(word in title for word in HIGH_TECH_WORDS):
        return "hightech"
    return "mid"


def pick_level(title: str, index: int) -> tuple[str, str]:
    """按岗位层级给出合理的学历/经验，同时保证整体分布不全部落在本科 3-5年。"""
    kind = classify(title)
    if kind == "senior":
        education = "硕士" if index % 3 == 0 else "本科"
        experience = "5年以上" if index % 4 == 0 else "3-5年"
        return education, experience
    if kind == "hightech":
        education = "本科" if index % 3 == 0 else "硕士"
        experience = "2-4年" if index % 2 == 0 else "3-5年"
        return education, experience
    if kind == "junior":
        education = "本科" if index % 3 == 0 else "大专"
        experience = "1-3年" if index % 2 == 0 else "不限"
        return education, experience
    return EDUCATION_CYCLE[index % len(EDUCATION_CYCLE)], EXPERIENCE_CYCLE[index % len(EXPERIENCE_CYCLE)]


def build_jd(city: str, industry: str, title: str, skills: list[str], education: str, experience: str) -> str:
    skill_text = "、".join(skills[:6]) or "相关专业技能"
    return (
        f"工作地点：{city}。负责{industry or '相关行业'}{title}相关工作，"
        f"核心工作围绕{skill_text}展开；参与方案制定、执行落地与效果复盘。"
        f"任职要求：{education}及以上学历，{experience}相关经验，熟悉{skill_text}，"
        f"具备良好的沟通协作与问题解决能力。"
    )


INSERT_SQL = (
    "INSERT INTO positions "
    "(title, company, industry, city, education, experience, jd_text, skills_json, "
    "domain, status, created_at, updated_at) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)"
)


def normalize_history(conn) -> None:
    print("== 统一历史写法")
    for label, sql in (
        ("经验去空格", "UPDATE positions SET experience = REPLACE(experience, ' ', '') WHERE experience LIKE '% %'"),
        ("在读硕士归为不限", "UPDATE positions SET experience = '不限' WHERE experience = '在读硕士'"),
        ("城市不限归为全国", "UPDATE positions SET city = '全国' WHERE city = '不限'"),
        ("字段去首尾空格", "UPDATE positions SET city = TRIM(city), education = TRIM(education), experience = TRIM(experience)"),
    ):
        cur = conn.execute(sql)
        print(f"   {label}: {cur.rowcount}")


def load_templates(conn) -> list[tuple[str, str, list[str], str]]:
    rows = conn.execute(
        "SELECT title, industry, skills_json, domain FROM positions "
        "WHERE status = 'active' ORDER BY id"
    ).fetchall()
    seen: set[str] = set()
    templates: list[tuple[str, str, list[str], str]] = []
    for row in rows:
        title = (row["title"] or "").strip()
        if not title or title in seen:
            continue
        seen.add(title)
        skills = []
        try:
            skills = [str(item).strip() for item in (json.loads(row["skills_json"] or "[]") or []) if str(item).strip()]
        except (TypeError, ValueError):
            skills = []
        templates.append((title, row["industry"] or "", skills, row["domain"] or "it"))
    return templates


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with db_session() as conn:
        normalize_history(conn)
        templates = load_templates(conn)
        existing = {
            ((row["title"] or "").strip(), (row["city"] or "").strip())
            for row in conn.execute("SELECT title, city FROM positions WHERE status = 'active'").fetchall()
        }
        print(f"\n== 生成城市岗位（模板 {len(templates)} 个）")
        inserted = 0
        per_city: dict[str, int] = {}
        for city_index, (city, quota) in enumerate(CITY_QUOTA.items()):
            count = 0
            cursor = 0
            while count < quota and cursor < len(templates) * 2:
                title, industry, skills, domain = templates[(city_index * 53 + cursor) % len(templates)]
                cursor += 1
                if (title, city) in existing:
                    continue
                education, experience = pick_level(title, city_index + count)
                company = f"{city}{COMPANY_SUFFIX[(city_index + count) % len(COMPANY_SUFFIX)]}"
                conn.execute(
                    INSERT_SQL,
                    (
                        title,
                        company,
                        industry,
                        city,
                        education,
                        experience,
                        build_jd(city, industry, title, skills, education, experience),
                        json.dumps(skills, ensure_ascii=False),
                        domain,
                        now,
                        now,
                    ),
                )
                existing.add((title, city))
                inserted += 1
                count += 1
            per_city[city] = count

        print("   各城市新增:", ", ".join(f"{city} {count}" for city, count in per_city.items()))
        print(f"   合计新增 {inserted} 个")

        if args.dry_run:
            conn.rollback()
            print("[DRY-RUN] 已回滚，未写入")
            return

        total = conn.execute("SELECT COUNT(*) AS c FROM positions WHERE status = 'active'").fetchone()["c"]
        print(f"\n== 写入后岗位总数: {total}")
        print("== 城市 Top10")
        for row in conn.execute(
            "SELECT city, COUNT(*) AS c FROM positions WHERE status = 'active' GROUP BY city ORDER BY c DESC LIMIT 10"
        ).fetchall():
            print(f"   {row['city']} {row['c']}")
        for column in ("education", "experience"):
            print(f"== {column}")
            for row in conn.execute(
                "SELECT %s AS v, COUNT(*) AS c FROM positions WHERE status = 'active' "
                "GROUP BY v ORDER BY c DESC" % column
            ).fetchall():
                print(f"   {row['v']} {row['c']}")


if __name__ == "__main__":
    main()
