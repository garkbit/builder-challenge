"""
Vendor discovery endpoints. Read-only here; the stretch exposure endpoint is added later.
These help an agent navigate (find a valid, active vendor id before creating a PO).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.errors import VendorNotFound
from app.domain.models import Vendor
from app.infra.db import get_session
from app.schemas.common import success
from app.schemas.vendor import serialize_vendor

router = APIRouter(prefix="/vendors", tags=["vendors"])


@router.get("")
def list_vendors(session: Session = Depends(get_session)):
    vendors = session.scalars(select(Vendor).order_by(Vendor.id)).all()
    return success({"vendors": [serialize_vendor(v) for v in vendors]})


@router.get("/{vendor_id}")
def get_vendor(vendor_id: str, session: Session = Depends(get_session)):
    vendor = session.get(Vendor, vendor_id)
    if vendor is None:
        raise VendorNotFound(vendor_id)
    return success(serialize_vendor(vendor))
