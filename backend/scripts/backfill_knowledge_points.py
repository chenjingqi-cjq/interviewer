"""Build a first knowledge-point layer from existing question-bank skill tags.

This is a deliberately conservative bootstrap: it does not invent expertise
descriptions. Each skill tag becomes a provisional knowledge point and each
question links to its first matching tag. Content editors can later refine
names/descriptions or re-map individual questions.

Idempotent: existing knowledge points and manually-set question mappings are
left untouched.
"""

from __future__ import annotations

import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import db_session, dumps, loads  # noqa: E402

MAX_TAG_CHARS = 80


def _tags(raw) -> list[str]:
    values = loads(raw, []) or []
    if not isinstance(values, list):
        return []
    result: list[str] = []
    for value in values:
        tag = str(value).strip()
        if tag and len(tag) <= MAX_TAG_CHARS and tag not in result:
            result.append(tag)
    return result


def main() -> None:
    now = datetime.now().isoformat(timespec="seconds")
    with db_session() as conn:
        rows = conn.execute(
            "SELECT id, domain, skill_tags_json FROM question_bank_items"
        ).fetchall()
        existing = conn.execute(
            "SELECT id, domain, name FROM knowledge_points"
        ).fetchall()
        by_key = {
            (str(row["domain"] or "it"), str(row["name"] or "").casefold()): int(row["id"])
            for row in existing
        }
        counts: Counter[tuple[str, str]] = Counter()
        display: dict[tuple[str, str], str] = {}
        for row in rows:
            domain = str(row["domain"] or "it")
            for tag in _tags(row["skill_tags_json"]):
                key = (domain, tag.casefold())
                counts[key] += 1
                display.setdefault(key, tag)

        created = 0
        for key, count in counts.most_common():
            if key in by_key:
                continue
            domain, folded = key
            tag = display[key]
            cursor = conn.execute(
                "INSERT INTO knowledge_points (parent_id, name, description, domain, tags_json, created_at) "
                "VALUES (NULL, ?, ?, ?, ?, ?)",
                (
                    tag,
                    f"由题库技能标签自动归纳，覆盖 {count} 道题；待内容编辑复核。",
                    domain,
                    dumps([tag]),
                    now,
                ),
            )
            by_key[key] = int(cursor.lastrowid)
            created += 1

        assignments: list[tuple[int, int]] = []
        unmapped = 0
        for row in rows:
            domain = str(row["domain"] or "it")
            point_id = None
            for tag in _tags(row["skill_tags_json"]):
                point_id = by_key.get((domain, tag.casefold()))
                if point_id:
                    break
            if point_id:
                assignments.append((point_id, int(row["id"])))
            else:
                unmapped += 1

        conn.executemany(
            "UPDATE question_bank_items SET knowledge_point_id = ? "
            "WHERE id = ? AND knowledge_point_id IS NULL",
            assignments,
        )
        total = conn.execute("SELECT COUNT(*) FROM knowledge_points").fetchone()[0]
        mapped = conn.execute(
            "SELECT COUNT(*) FROM question_bank_items WHERE knowledge_point_id IS NOT NULL"
        ).fetchone()[0]
        print(
            f"knowledge points created={created}, total={total}; "
            f"question mappings offered={len(assignments)}, mapped={mapped}, unmapped={unmapped}"
        )


if __name__ == "__main__":
    main()
