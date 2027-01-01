"""运营后台：真实岗位数据源同步与文件导入。"""

from __future__ import annotations

import requests
from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from pydantic import BaseModel, Field

from ..db import loads
from ..models import error_response
from ..services.audit import write_audit
from ..services import cache
from ..services.job_sources import sync as job_sync
from .auth import require_admin, require_permission, require_permission_view

router = APIRouter(
    prefix="/api/admin/positions",
    tags=["admin-positions-sync"],
    dependencies=[Depends(require_admin)],
)

MAX_FILE_BYTES = 20 * 1024 * 1024


class SyncRequest(BaseModel):
    source: str = "gov_mohrss"
    keyword: str = ""
    pages: int = Field(1, ge=1, le=100)
    education: str = ""
    area: str = ""
    delay: float = Field(0.5, ge=0, le=5)
    replace_generated: bool = False
    url: str = ""
    api_key: str = ""
    items_path: str = "items"
    field_map: dict[str, str] = Field(default_factory=dict)
    limit: int = Field(100, ge=1, le=1000)


@router.get("/sources")
def list_sources(_admin: dict = Depends(require_permission_view("positions"))):
    return {"items": job_sync.source_list()}


@router.get("/runs")
def list_sync_runs(
    limit: int = Query(20, ge=1, le=100),
    _admin: dict = Depends(require_permission_view("positions")),
):
    items = job_sync.list_runs(limit)
    for item in items:
        item["detail"] = loads(item.pop("detail_json", ""), {}) or {}
    return {"items": items}


@router.post("/sync")
def sync_positions(
    payload: SyncRequest,
    admin: dict = Depends(require_permission("positions")),
):
    try:
        if payload.source == "gov_mohrss":
            result = job_sync.run_gov_sync(
                pages=payload.pages,
                keyword=payload.keyword,
                education=payload.education,
                area=payload.area,
                delay=payload.delay,
                replace_generated=payload.replace_generated,
                operator_id=admin["id"],
            )
        elif payload.source == "api":
            result = job_sync.run_api_sync(
                url=payload.url,
                api_key=payload.api_key,
                items_path=payload.items_path,
                field_map=payload.field_map,
                limit=payload.limit,
                replace_generated=payload.replace_generated,
                operator_id=admin["id"],
            )
        else:
            return error_response(
                "INVALID_ARGUMENT",
                "该来源需要通过文件导入接口上传文件",
                422,
            )
    except ValueError as exc:
        return error_response("INVALID_ARGUMENT", str(exc), 422)
    except requests.RequestException as exc:
        return error_response("SOURCE_UNAVAILABLE", f"数据源请求失败：{exc}", 502)
    except Exception as exc:  # noqa: BLE001 - 同步失败需要把原因返回给运营
        return error_response("SYNC_FAILED", f"同步失败：{exc}", 500)

    write_audit(admin["id"], "position_sync", "position", result.get("run_id"), {
        "source": payload.source,
        "inserted": result.get("inserted"),
        "updated": result.get("updated"),
        "replaced": result.get("replaced"),
    })
    cache.invalidate("positions:")
    return result


@router.post("/import")
async def import_positions(
    file: UploadFile = File(...),
    source: str = Form("dataset"),
    replace_generated: bool = Form(False),
    admin: dict = Depends(require_permission("positions")),
):
    if source not in ("dataset", "enterprise"):
        return error_response("INVALID_ARGUMENT", "来源仅支持 dataset / enterprise", 422)
    if file.size is not None and file.size > MAX_FILE_BYTES:
        return error_response("INVALID_ARGUMENT", "文件超过 20MB 限制", 413)
    data = await file.read(MAX_FILE_BYTES + 1)
    if not data:
        return error_response("INVALID_ARGUMENT", "文件为空", 422)
    if len(data) > MAX_FILE_BYTES:
        return error_response("INVALID_ARGUMENT", "文件超过 20MB 限制", 413)
    try:
        result = job_sync.run_file_sync(
            data,
            file.filename or "positions.csv",
            source=source,
            replace_generated=replace_generated,
            operator_id=admin["id"],
        )
    except ValueError as exc:
        return error_response("INVALID_ARGUMENT", str(exc), 422)
    except Exception as exc:  # noqa: BLE001
        return error_response("SYNC_FAILED", f"导入失败：{exc}", 500)

    write_audit(admin["id"], "position_import", "position", result.get("run_id"), {
        "source": source,
        "filename": file.filename,
        "inserted": result.get("inserted"),
        "updated": result.get("updated"),
        "replaced": result.get("replaced"),
    })
    cache.invalidate("positions:")
    return result
