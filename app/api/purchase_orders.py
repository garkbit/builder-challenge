"""Purchase-order endpoints (REQUIREMENTS.md C6, C7, C8, C9).

Transport layer only: parse the request, run the service, serialize the result into the
envelope. No business logic here.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from starlette.requests import Request

from app.api.envelope import ok
from app.api.idempotent import run_idempotent
from app.api.parsing import read_json_dict, validate_model
from app.api.schemas import POCreate, ReceiveRequest
from app.api.serializers import po_to_dict
from app.db import get_db
from app.services.po_service import create_po, get_po_or_404, submit_po
from app.services.receipt_service import receive_goods

router = APIRouter()


@router.post("/purchase-orders", status_code=201)
async def create_purchase_order(request: Request, db: Session = Depends(get_db)):
    # Optional Idempotency-Key (honored if present) so a retried create doesn't duplicate.
    data = await read_json_dict(request)

    def produce():
        payload = validate_model(POCreate, data)
        po = create_po(db, payload)
        return 201, po_to_dict(po)

    return run_idempotent(request, data, produce, required=False)


@router.post("/purchase-orders/{po_id}/submit")
async def submit_purchase_order(po_id: str, request: Request, db: Session = Depends(get_db)):
    po, was_noop = submit_po(db, po_id)
    # meta.noop=true marks an idempotent re-submit (REQUIREMENTS.md C3).
    return ok(request, po_to_dict(po), meta={"noop": True} if was_noop else None)


@router.post("/purchase-orders/{po_id}/receive")
async def receive_purchase_order(po_id: str, request: Request, db: Session = Depends(get_db)):
    # Idempotency-Key is REQUIRED here: receive is additive and double-count-prone, so an
    # un-keyed retry must be impossible (REQUIREMENTS.md C8/C3).
    data = await read_json_dict(request)

    def produce():
        payload = validate_model(ReceiveRequest, data)
        po = receive_goods(db, po_id, payload)
        return 200, po_to_dict(po)

    return run_idempotent(request, data, produce, required=True)


@router.get("/purchase-orders/{po_id}")
async def get_purchase_order(po_id: str, request: Request, db: Session = Depends(get_db)):
    po = get_po_or_404(db, po_id)
    return ok(request, po_to_dict(po))
