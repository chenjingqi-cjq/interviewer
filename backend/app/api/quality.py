"""内容质量评测结果只读接口：读取评测脚本产出的 last_report.json。

评测脚本由 `backend/scripts/eval_quality.py` 生成报告文件；文件缺失时返回空态，
前端按「尚未运行评测」展示，而不是报错。
"""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, Depends

from ..db import BACKEND_DIR
from .admin_content import require_permission_view
from .auth import require_admin

router = APIRouter(
    prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)]
)

# 评测脚本输出位置：backend/eval/last_report.json。
QUALITY_REPORT_PATH = Path(BACKEND_DIR) / "eval" / "last_report.json"

# 五项固定指标及其目标值（数值口径与评测脚本一致）。
METRIC_FIELDS = (
    "position_relevance",
    "duplicate_rate",
    "reference_hit_rate",
    "score_consistency_stddev",
    "latency_p95_ms",
)
TARGETS = {
    "position_relevance": 70,
    "duplicate_rate": 5,
    "reference_hit_rate": 80,
    "score_consistency_stddev": 3,
    "latency_p95_ms": 8000,
}


def _empty_payload() -> dict:
    return {
        "generated_at": None,
        "metrics": None,
        "targets": dict(TARGETS),
        "cases_total": 0,
        "cases_covered": 0,
    }


def _number(value):
    """只接受数值，布尔与字符串一律视为缺失。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


@router.get("/quality")
def admin_quality(_admin: dict = Depends(require_permission_view("ops"))):
    """返回评测时间、五项指标、目标值与用例覆盖数；文件不存在返回空态。"""
    if not QUALITY_REPORT_PATH.exists():
        return _empty_payload()
    try:
        raw = json.loads(QUALITY_REPORT_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _empty_payload()
    if not isinstance(raw, dict):
        return _empty_payload()

    raw_metrics = raw.get("metrics")
    if not isinstance(raw_metrics, dict):
        raw_metrics = {}
    # 兼容脚本把指标平铺在顶层的写法。
    metrics = {
        field: _number(raw_metrics.get(field, raw.get(field))) for field in METRIC_FIELDS
    }
    try:
        cases_total = int(raw.get("cases_total") or 0)
    except (TypeError, ValueError):
        cases_total = 0
    try:
        cases_covered = int(raw.get("cases_covered") or 0)
    except (TypeError, ValueError):
        cases_covered = 0
    return {
        "generated_at": raw.get("generated_at"),
        "metrics": metrics,
        "targets": dict(TARGETS),
        "cases_total": cases_total,
        "cases_covered": cases_covered,
    }
