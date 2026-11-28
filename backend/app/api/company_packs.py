"""公开的公司面试官包列表。"""

from __future__ import annotations

from fastapi import APIRouter

from ..services import company_packs

router = APIRouter(prefix="/api/company-packs", tags=["company-packs"])


@router.get("")
def list_company_packs():
    packs = company_packs.list_packs()
    return {
        "items": packs,
        "total": len(packs),
        "note": "参考画像，不是公司官方面试标准；用于出题风格与技能重点。",
    }
