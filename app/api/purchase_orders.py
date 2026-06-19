"""Purchase-order endpoints (REQUIREMENTS.md C6, C7, C8, C9).

Transport layer only: parse the request, call the service, serialize the result into the
envelope. No business logic here.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from starlette.requests import Request

from app.api.envelope import ok
from app.api.parsing import parse_body
from app.api.schemas import POCreate
from app.api.serializers import po_to_dict
from app.db import get_db
from app.services.po_service import create_po, get_po_or_404, submit_po

router = APIRouter()


@router.post("/purchase-orders", status_code=201)
async def create_purchase_order(request: Request, db: Session = Depends(get_db)):
    payload = await parse_body(request, POCreate)
    po = create_po(db, payload)
    return ok(request, po_to_dict(po), status_code=201)


@router.post("/purchase-orders/{po_id}/submit")
async def submit_purchase_order(po_id: str, request: Request, db: Session = Depends(get_db)):
    po, was_noop = submit_po(db, po_id)
    # meta.noop=true marks an idempotent re-submit (REQUIREMENTS.md C3).
    return ok(request, po_to_dict(po), meta={"noop": True} if was_noop else None)


@router.get("/purchase-orders/{po_id}")
async def get_purchase_order(po_id: str, request: Request, db: Session = Depends(get_db)):
    po = get_po_or_404(db, po_id)
    return ok(request, po_to_dict(po))
