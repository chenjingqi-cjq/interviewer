"""通用：查询某 domain 现有岗位标题（去重基线）+ 题库每题型题量。
用法：python _check_domain.py <domain>
用完保留，供后续行业复用。
"""
import os
import sys
import pymysql

DB_CONFIG = dict(
    host="127.0.0.1", port=3306, user="teae",
    password=os.environ.get("MYSQL_PASSWORD", ""),
    database="teae", charset="utf8mb4",
    cursorclass=pymysql.cursors.DictCursor,
)

dom = sys.argv[1] if len(sys.argv) > 1 else ""
if not dom:
    print("用法: python _check_domain.py <domain>")
    sys.exit(1)

conn = pymysql.connect(**DB_CONFIG)
try:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT title, company, skills_json, industry FROM positions "
            f"WHERE domain='{dom}' AND status='active' ORDER BY title"
        )
        rows = cur.fetchall()
        ind = rows[0]["industry"] if rows else "?"
        print(f"== {dom} 现有岗位: {len(rows)} 个  industry={ind} ==")
        for r in rows:
            print(f"  - {r['title']}  | {r['company']}  | {r['skills_json']}")

        cur.execute(
            "SELECT type, COUNT(*) AS c FROM question_bank_items "
            f"WHERE domain='{dom}' AND status='approved' GROUP BY type ORDER BY type"
        )
        qrows = cur.fetchall()
        total = sum(r["c"] for r in qrows)
        print(f"\n== {dom} 题库每题型（合计 {total}）==")
        for r in qrows:
            print(f"  {r['type']:18s} {r['c']}")
        cur.execute(
            "SELECT COUNT(*) AS c FROM question_bank_items "
            f"WHERE domain='{dom}' AND status='approved' AND text LIKE '%实战视角%'"
        )
        print(f"  后缀题: {cur.fetchone()['c']}")
finally:
    conn.close()
