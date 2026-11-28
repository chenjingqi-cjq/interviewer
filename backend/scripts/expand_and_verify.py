"""通用：扩某行业题库到 target/题型，并复核质量。

流程：
1. 调用 expand_question_bank.py --domain X --target N --dry-run，检查后缀率；
   若后缀 > 0 则中止（不执行正式写入），提示需要人工介入。
2. 后缀为 0 时，正式执行 expand_question_bank.py --domain X --target N。
3. 复核：每题型>=N、同行业0重复、后缀题=0，打印 PASS/FAIL。

用法：python expand_and_verify.py <domain> [--target 50]
"""
from __future__ import annotations
import os

import argparse
import re
import subprocess
import sys

import pymysql

DB_CONFIG = dict(
    host="127.0.0.1", port=3306, user="teae",
    password=os.environ.get("MYSQL_PASSWORD", ""),
    database="teae", charset="utf8mb4",
    cursorclass=pymysql.cursors.DictCursor,
)

HERE = r"d:\TRAE\teae\backend\scripts"
EXPAND = "expand_question_bank.py"


def run_expand(domain: str, target: int, dry_run: bool) -> str:
    cmd = [sys.executable, EXPAND, "--domain", domain, "--target", str(target)]
    if dry_run:
        cmd.append("--dry-run")
    res = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True, encoding="utf-8")
    out = (res.stdout or "") + (res.stderr or "")
    print(out, end="" if out.endswith("\n") else "\n")
    if res.returncode != 0:
        raise RuntimeError(f"expand 失败 (exit={res.returncode})")
    return out


def parse_suffix(output: str) -> int:
    m = re.search(r"靠后缀区分\s*(\d+)\s*道", output)
    return int(m.group(1)) if m else -1


def verify(domain: str, target: int) -> bool:
    conn = pymysql.connect(**DB_CONFIG)
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT type, COUNT(*) AS c FROM question_bank_items "
                f"WHERE domain='{domain}' AND status='approved' GROUP BY type ORDER BY type"
            )
            rows = cur.fetchall()
            total = sum(r["c"] for r in rows)
            ok = all(r["c"] >= target for r in rows)
            print(f"\n== {domain} 每题型题量（目标 {target}，合计 {total}）==")
            for r in rows:
                flag = "OK" if r["c"] >= target else "!!"
                print(f"  [{flag}] {r['type']:18s} {r['c']}")
            cur.execute(
                "SELECT text, COUNT(*) AS c FROM question_bank_items "
                f"WHERE domain='{domain}' AND status='approved' GROUP BY text HAVING c > 1"
            )
            dups = cur.fetchall()
            print(f"同行业重复题目: {len(dups)}")
            cur.execute(
                "SELECT COUNT(*) AS c FROM question_bank_items "
                f"WHERE domain='{domain}' AND status='approved' AND text LIKE '%实战视角%'"
            )
            suffix = cur.fetchone()["c"]
            print(f"后缀题: {suffix}")
            cur.execute("SELECT COUNT(*) AS q FROM question_bank_items WHERE status='approved'")
            print(f"题库总数: {cur.fetchone()['q']}")
            passed = ok and not dups and suffix == 0
            print(f"复核结论: {'PASS' if passed else 'FAIL'}")
            return passed
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("domain")
    parser.add_argument("--target", type=int, default=50)
    args = parser.parse_args()

    print(f"### [1/3] dry-run 校验后缀率（domain={args.domain}, target={args.target}）")
    out = run_expand(args.domain, args.target, dry_run=True)
    suffix = parse_suffix(out)
    if suffix < 0:
        print("[WARN] 未解析到后缀计数，默认继续")
    elif suffix > 0:
        print(f"[ABORT] dry-run 后缀区分 {suffix} 道 > 0，已中止正式写入，请人工检查模板/岗位组合。")
        sys.exit(2)
    else:
        print("[OK] 后缀率为 0，继续正式写入")

    print(f"\n### [2/3] 正式写入")
    run_expand(args.domain, args.target, dry_run=False)

    print(f"\n### [3/3] 质量复核")
    ok = verify(args.domain, args.target)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
