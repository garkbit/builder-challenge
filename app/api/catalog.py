"""Reference SKU catalogue endpoint, so callers can discover valid SKUs and prices."""
from __future__ import annotations

from fastapi import APIRouter

from app.domain.catalog import REFERENCE_SKUS
from app.schemas.common import success

router = APIRouter(tags=["catalog"])


@router.get("/skus")
def list_skus():
    return success({"skus": REFERENCE_SKUS})
