"""岗位同步编排：拉取 → 归一 → 去重入库 → 记录运行结果。

所有来源共用同一套入库逻辑；同步成功且数量达标时，可把历史示例岗位
（source='generated'）整体下线，实现「真实数据替换演示数据」。
"""

from __future__ import annotations

from datetime import datetime

from ...db import db_session, dumps
from . import file_import, gov_mohrss, remote_api
from .base import NormalizedPosition, make_dedup_key

MIN_REPLACE = 50
SOURCE_LABELS: dict[str, dict] = {
    "gov_mohrss": {
        "name": gov_mohrss.SOURCE_NAME,
        "kind": "remote",
        "description": "中国公共招聘网公开岗位，合规采集，含岗位名/单位/地区/薪资/描述",
    },
    "dataset": {
        "name": "公开数据集",
        "kind": "file",
        "description": "CSV / JSON / XLSX 招聘数据集导入",
    },
    "enterprise": {
        "name": "企业自有数据",
        "kind": "file",
        "description": "企业 ATS / HR 系统导出文件导入",
    },
    "api": {
        "name": "第三方招聘 API",
        "kind": "remote",
        "description": "按 JSON 字段映射接入第三方招聘 API，需要地址与凭据",
    },
}


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def source_list() -> list[dict]:
    return [{"key": key, **value} for key, value in SOURCE_LABELS.items()]


def _start_run(conn, source: str, operator_id: int | None, detail: dict) -> int:
    cursor = conn.execute(
        "INSERT INTO position_sync_runs (source, status, detail_json, operator_id, started_at) "
        "VALUES (?, 'running', ?, ?, ?)",
        (source, dumps(detail), operator_id, _now()),
    )
    return int(cursor.lastrowid)


def _fail_run(run_id: int, error: str) -> None:
    with db_session() as conn:
        conn.execute(
            "UPDATE position_sync_runs SET status = 'failed', error = ?, finished_at = ? "
            "WHERE id = ?",
            (error[:4000], _now(), run_id),
        )


def _upsert(conn, item: NormalizedPosition, now: str) -> bool:
    """按去重键更新或插入，返回 True 表示新增。"""
    dedup_key = make_dedup_key(item.title, item.company, item.city)
    if not dedup_key:
        return False
    row = conn.execute(
        "SELECT id FROM positions WHERE dedup_key = ? LIMIT 1", (dedup_key,)
    ).fetchone()
    values = (
        item.title.strip(),
        item.company.strip(),
        item.industry.strip(),
        item.city.strip(),
        item.education or "不限",
        item.experience or "不限",
        item.jd_text,
        dumps(item.skills),
        item.domain or "it",
        item.salary,
        item.source,
        item.source_ref,
        item.source_url,
        item.published_at,
        dumps(item.raw),
    )
    if row is not None:
        conn.execute(
            "UPDATE positions SET title = ?, company = ?, industry = ?, city = ?, "
            "education = ?, experience = ?, jd_text = ?, skills_json = ?, domain = ?, "
            "salary = ?, source = ?, source_ref = ?, source_url = ?, published_at = ?, "
            "raw_json = ?, status = 'active', updated_at = ? WHERE id = ?",
            (*values, now, row["id"]),
        )
        return False
    conn.execute(
        "INSERT INTO positions (title, company, industry, city, education, experience, "
        "jd_text, skills_json, domain, salary, source, source_ref, source_url, "
        "published_at, raw_json, status, dedup_key, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?)",
        (*values, dedup_key, now, now),
    )
    return True


def _persist(
    run_id: int,
    items: list[NormalizedPosition],
    source: str,
    replace_generated: bool,
) -> dict:
    counts = {
        "fetched": len(items),
        "inserted": 0,
        "updated": 0,
        "skipped": 0,
        "replaced": 0,
    }
    now = _now()
    with db_session() as conn:
        for item in items:
            if not item.title or not item.title.strip():
                counts["skipped"] += 1
                continue
            if _upsert(conn, item, now):
                counts["inserted"] += 1
            else:
                counts["updated"] += 1
        if replace_generated and counts["inserted"] + counts["updated"] >= MIN_REPLACE:
            cursor = conn.execute(
                "UPDATE positions SET status = 'offline', updated_at = ? "
                "WHERE source = 'generated' AND status = 'active'",
                (now,),
            )
            counts["replaced"] = max(0, int(cursor.rowcount))
        conn.execute(
            "UPDATE position_sync_runs SET status = 'success', fetched = ?, inserted = ?, "
            "updated = ?, skipped = ?, replaced = ?, finished_at = ? WHERE id = ?",
            (
                counts["fetched"],
                counts["inserted"],
                counts["updated"],
                counts["skipped"],
                counts["replaced"],
                now,
                run_id,
            ),
        )
    return {"run_id": run_id, "source": source, **counts}


def run_sync(
    fetcher,
    source: str,
    replace_generated: bool = False,
    operator_id: int | None = None,
    detail: dict | None = None,
) -> dict:
    """执行一次同步；抓取或入库失败时记录 failed 并抛出错误。"""
    with db_session() as conn:
        run_id = _start_run(conn, source, operator_id, detail or {})
    try:
        items = list(fetcher())
    except Exception as exc:  # noqa: BLE001 - 失败原因需要原样记录
        _fail_run(run_id, str(exc))
        raise
    try:
        return _persist(run_id, items, source, replace_generated)
    except Exception as exc:  # noqa: BLE001
        _fail_run(run_id, str(exc))
        raise


def run_gov_sync(
    pages: int = 1,
    keyword: str = "",
    education: str = "",
    area: str = "",
    delay: float = 0.5,
    replace_generated: bool = False,
    operator_id: int | None = None,
) -> dict:
    detail = {
        "pages": pages,
        "keyword": keyword,
        "education": education,
        "area": area,
    }
    return run_sync(
        lambda: gov_mohrss.fetch_positions(
            pages=pages,
            keyword=keyword,
            education=education,
            area=area,
            delay=delay,
        ),
        gov_mohrss.SOURCE,
        replace_generated=replace_generated,
        operator_id=operator_id,
        detail=detail,
    )


def run_file_sync(
    data: bytes,
    filename: str,
    source: str = "dataset",
    replace_generated: bool = False,
    operator_id: int | None = None,
) -> dict:
    if source not in ("dataset", "enterprise"):
        raise ValueError("文件导入来源仅支持 dataset / enterprise")
    rows = file_import.parse_file(data, filename)
    items = file_import.positions_from_rows(rows, source=source)
    return run_sync(
        lambda: items,
        source,
        replace_generated=replace_generated,
        operator_id=operator_id,
        detail={"filename": filename, "rows": len(rows)},
    )


def run_api_sync(
    url: str,
    api_key: str = "",
    items_path: str = "items",
    field_map: dict | None = None,
    limit: int = 100,
    replace_generated: bool = False,
    operator_id: int | None = None,
) -> dict:
    return run_sync(
        lambda: remote_api.fetch_positions(
            url=url,
            api_key=api_key,
            items_path=items_path,
            field_map=field_map,
            limit=limit,
        ),
        "api",
        replace_generated=replace_generated,
        operator_id=operator_id,
        detail={"url": url, "items_path": items_path, "limit": limit},
    )


def list_runs(limit: int = 20) -> list[dict]:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM position_sync_runs ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(row) for row in rows]
