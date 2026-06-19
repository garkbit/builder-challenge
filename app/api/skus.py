"""SKU catalog read endpoint (supporting read for agent convenience)."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from starlette.requests import Request

from app.api.envelope import ok
from app.api.serializers import sku_to_dict
from app.db import get_db
from app.domain.models import Sku

router = APIRouter()


@router.get("/skus")
async def list_skus(request: Request, db: Session = Depends(get_db)):
    # Collections come back as {"items": [...]} in a stable order (SKUs by sku) — C1.
    skus = db.query(Sku).order_by(Sku.sku).all()
    return ok(request, {"items": [sku_to_dict(s) for s in skus]})
