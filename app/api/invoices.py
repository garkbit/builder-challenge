"""Invoice endpoints (REQUIREMENTS.md C10, C11, C12).

Transport layer only: parse, run the service, serialize. No business logic here.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from starlette.requests import Request

from app.api.envelope import ok
from app.api.idempotent import run_idempotent
from app.api.parsing import read_json_dict, validate_model
from app.api.schemas import InvoiceCreate
from app.api.serializers import invoice_to_dict
from app.db import get_db
from app.services.gl_service import approve_invoice
from app.services.invoice_service import create_invoice, get_invoice_or_404, match_invoice

router = APIRouter()


@router.post("/invoices", status_code=201)
async def create_invoice_endpoint(request: Request, db: Session = Depends(get_db)):
    # Optional Idempotency-Key (honored if present) so a retried create doesn't duplicate.
    data = await read_json_dict(request)

    def produce():
        payload = validate_model(InvoiceCreate, data)
        inv = create_invoice(db, payload)
        return 201, invoice_to_dict(inv)

    return run_idempotent(request, data, produce, required=False)


@router.post("/invoices/{invoice_id}/match")
async def match_invoice_endpoint(invoice_id: str, request: Request, db: Session = Depends(get_db)):
    inv, was_noop = match_invoice(db, invoice_id)
    return ok(request, invoice_to_dict(inv), meta={"noop": True} if was_noop else None)


@router.post("/invoices/{invoice_id}/approve")
async def approve_invoice_endpoint(invoice_id: str, request: Request, db: Session = Depends(get_db)):
    inv, was_noop = approve_invoice(db, invoice_id)
    return ok(request, invoice_to_dict(inv), meta={"noop": True} if was_noop else None)


@router.get("/invoices/{invoice_id}")
async def get_invoice_endpoint(invoice_id: str, request: Request, db: Session = Depends(get_db)):
    inv = get_invoice_or_404(db, invoice_id)
    return ok(request, invoice_to_dict(inv))
