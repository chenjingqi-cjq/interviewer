"""P0 上线配置修复：评分规则与损坏的面试模板。

用法（在 backend 目录执行）：
    python scripts/repair_p0_config.py --apply

默认只打印将要做的变更；加 --apply 才写库。脚本幂等，可重复执行。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.db import db_session  # noqa: E402

SIX_DIMENSIONS = {
    "professional": 17,
    "logic": 17,
    "expression": 17,
    "job_match": 17,
    "adaptability": 16,
    "professionalism": 16,
}
SIX_KEYS = set(SIX_DIMENSIONS)
DEFAULT_NAME = "默认规则"
DAMAGED_MARKERS = ("损坏", "test", "测试规则")
DOMAIN_LABELS = {
    "it": "IT",
    "aquatic": "水产",
    "industrial": "工业",
    "finance": "金融",
    "healthcare": "医疗",
    "education": "教育",
    "retail": "零售",
    "logistics": "物流",
    "new_energy": "新能源",
    "semiconductor": "半导体",
    "automotive": "汽车",
    "media": "传媒",
    "consulting": "咨询",
    "telecom": "通信",
    "real_estate": "地产",
    "petrochemical": "石化",
    "gaming": "游戏",
    "hospitality": "酒店",
    "agriculture": "农业",
    "aerospace": "航空",
    "maritime": "船舶",
    "textile": "纺织",
    "food_beverage": "食品",
    "consumer_electronics": "消费电子",
    "home_decoration": "家装",
    "sports_fitness": "健身",
    "law": "法律",
    "mom_baby": "母婴",
}


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _loads(value, fallback):
    try:
        data = json.loads(value or "")
    except (TypeError, ValueError):
        return fallback
    return data if isinstance(data, type(fallback)) else fallback


def _is_six_dimension(weights) -> bool:
    return isinstance(weights, dict) and set(weights) == SIX_KEYS


def repair_scoring(conn, apply: bool) -> list[str]:
    changes: list[str] = []
    rows = conn.execute("SELECT * FROM scoring_rules ORDER BY id").fetchall()
    if not rows:
        changes.append("scoring_rules 为空：将创建默认六维规则")
        if apply:
            conn.execute(
                "INSERT INTO scoring_rules (name, dimension_weights_json, "
                "grade_ranges_json, report_modules_json, is_active, version, created_at) "
                "VALUES (?, ?, ?, ?, 1, 1, ?)",
                (
                    DEFAULT_NAME,
                    json.dumps(SIX_DIMENSIONS, ensure_ascii=False),
                    json.dumps(
                        [
                            {"min": 80, "grade": "strong_hire", "label": "强烈推荐"},
                            {"min": 65, "grade": "hire", "label": "推荐"},
                            {"min": 50, "grade": "hold", "label": "待定"},
                            {"min": 0, "grade": "no_hire", "label": "不推荐"},
                        ],
                        ensure_ascii=False,
                    ),
                    json.dumps(
                        {
                            "overview": True,
                            "dimensions": True,
                            "questions": True,
                            "suggestions": True,
                            "knowledge_points": True,
                            "playback": True,
                        },
                        ensure_ascii=False,
                    ),
                    _now(),
                ),
            )
        return changes

    active = [row for row in rows if int(row["is_active"] or 0) == 1]
    default = next(
        (
            row for row in rows
            if row["name"] == DEFAULT_NAME
            or _is_six_dimension(_loads(row["dimension_weights_json"], {}))
        ),
        None,
    )
    active_bad = [row for row in active if not _is_six_dimension(
        _loads(row["dimension_weights_json"], {})
    )]
    active_ok = [row for row in active if _is_six_dimension(
        _loads(row["dimension_weights_json"], {})
    )]

    if active_bad:
        changes.append(
            "停用非六维/测试评分规则："
            + "、".join(f"#{row['id']} {row['name']}" for row in active_bad)
        )
        if apply:
            conn.execute(
                "UPDATE scoring_rules SET is_active = 0 WHERE id IN ("
                + ",".join("?" for _ in active_bad) + ")",
                tuple(int(row["id"]) for row in active_bad),
            )

    # 历史测试规则即使已停用也改名，避免运营在后台误选。
    for row in rows:
        if "测试" in str(row["name"] or ""):
            changes.append(f"重命名历史测试规则：#{row['id']} {row['name']} → 旧版五维（已停用）")
            if apply:
                conn.execute(
                    "UPDATE scoring_rules SET name = ? WHERE id = ?",
                    ("旧版五维（已停用）", int(row["id"])),
                )

    if default is None:
        changes.append("没有默认六维规则：将创建并启用")
        if apply:
            conn.execute(
                "INSERT INTO scoring_rules (name, dimension_weights_json, "
                "grade_ranges_json, report_modules_json, is_active, version, created_at) "
                "VALUES (?, ?, ?, ?, 1, 1, ?)",
                (
                    DEFAULT_NAME,
                    json.dumps(SIX_DIMENSIONS, ensure_ascii=False),
                    "[]",
                    "{}",
                    _now(),
                ),
            )
    elif not active_ok:
        changes.append(f"启用默认六维规则：#{default['id']} {default['name']}")
        if apply:
            conn.execute("UPDATE scoring_rules SET is_active = 0")
            conn.execute(
                "UPDATE scoring_rules SET is_active = 1 WHERE id = ?",
                (int(default["id"]),),
            )

    if not changes:
        changes.append("评分规则已是默认六维，无需修改")
    return changes


def repair_templates(conn, apply: bool) -> list[str]:
    changes: list[str] = []
    rows = conn.execute("SELECT * FROM interview_templates ORDER BY id").fetchall()
    damaged = []
    for row in rows:
        domain = str(row["domain"] or "it")
        expected_name = f"标准面试 · {DOMAIN_LABELS.get(domain, domain.upper())}"
        name = str(row["name"] or "")
        if name == expected_name:
            continue
        if any(marker in name for marker in DAMAGED_MARKERS) or name.startswith("标准面试 · "):
            damaged.append((row, expected_name))
    if not damaged:
        changes.append("面试模板无损坏名称，无需修改")
        return changes

    for row, new_name in damaged:
        changes.append(
            f"修复模板 #{row['id']}：{row['name']} → {new_name}"
        )
        if apply:
            conn.execute(
                "UPDATE interview_templates SET name = ?, dimension_weights_json = ?, "
                "question_count = ?, duration_minutes = ?, followup_layers = ?, "
                "version = version + 1, updated_at = ? WHERE id = ?",
                (
                    new_name,
                    json.dumps(SIX_DIMENSIONS, ensure_ascii=False),
                    8,
                    20,
                    2,
                    _now(),
                    int(row["id"]),
                ),
            )
            conn.execute(
                "UPDATE interview_template_versions SET name = ? "
                "WHERE template_id = ? AND (name LIKE '%损坏%' OR name LIKE '标准面试 · %')",
                (new_name, int(row["id"])),
            )
    return changes


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="写库；不加只预览")
    args = parser.parse_args()

    with db_session() as conn:
        scoring = repair_scoring(conn, args.apply)
        templates = repair_templates(conn, args.apply)

    mode = "已应用" if args.apply else "预览（未写库）"
    print(f"[repair_p0_config] {mode}")
    for line in scoring + templates:
        print("  -", line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
