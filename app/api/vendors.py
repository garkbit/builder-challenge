"""Vendor read endpoints (supporting reads for agent convenience)."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from starlette.requests import Request

from app.api.envelope import ok
from app.api.serializers import vendor_to_dict
from app.db import get_db
from app.domain.errors import AppError
from app.domain.models import Vendor

router = APIRouter()


@router.get("/vendors")
async def list_vendors(request: Request, db: Session = Depends(get_db)):
    # Collections come back as {"items": [...]} in a stable order (vendors by id) — C1.
    vendors = db.query(Vendor).order_by(Vendor.id).all()
    return ok(request, {"items": [vendor_to_dict(v) for v in vendors]})


@router.get("/vendors/{vendor_id}")
async def get_vendor(vendor_id: str, request: Request, db: Session = Depends(get_db)):
    vendor = db.get(Vendor, vendor_id)
    if vendor is None:
        raise AppError("VENDOR_NOT_FOUND", details={"vendor_id": vendor_id})
    return ok(request, vendor_to_dict(vendor))
