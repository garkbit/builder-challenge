"""
HTTP transport for invoices: create and 3-way match. (Approve + GL posting is added in Slice 3.)
Same pattern as the PO router — idempotency check, one service call, serialize, wrap.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Header, Request
from sqlalchemy.orm import Session

from app.infra.db import get_session
from app.schemas.common import success
from app.schemas.invoice import (
    CreateInvoiceRequest,
    serialize_gl_posting,
    serialize_invoice,
    serialize_match,
)
from app.services import invoice_service

router = APIRouter(prefix="/invoices", tags=["invoices"])

IdempotencyKey = Header(default=None, alias="Idempotency-Key")


@router.post("", status_code=201)
def create_invoice(
    payload: CreateInvoiceRequest,
    request: Request,
    session: Session = Depends(get_session),
    idempotency_key: Optional[str] = IdempotencyKey,
):
    store = request.app.state.idempotency
    body = payload.model_dump()
    replay = store.lookup(idempotency_key, body)
    if replay is not None:
        return success(replay, status_code=201, idempotent_replay=True)

    invoice = invoice_service.create_invoice(
        session,
        vendor_id=payload.vendor_id,
        po_id=payload.po_id,
        invoice_number=payload.invoice_number,
        amount=payload.amount,
    )
    data = serialize_invoice(invoice)
    store.save(idempotency_key, body, data)
    return success(data, status_code=201)


@router.post("/{invoice_id}/match")
def match_invoice(
    invoice_id: str,
    request: Request,
    session: Session = Depends(get_session),
    idempotency_key: Optional[str] = IdempotencyKey,
):
    store = request.app.state.idempotency
    body = {"invoice_id": invoice_id}
    replay = store.lookup(idempotency_key, body)
    if replay is not None:
        return success(replay, idempotent_replay=True)

    invoice, result = invoice_service.match_invoice(session, invoice_id=invoice_id)
    data = {"invoice": serialize_invoice(invoice), "match": serialize_match(result)}
    store.save(idempotency_key, body, data)
    return success(data)


@router.post("/{invoice_id}/approve")
def approve_invoice(
    invoice_id: str,
    request: Request,
    session: Session = Depends(get_session),
    idempotency_key: Optional[str] = IdempotencyKey,
):
    store = request.app.state.idempotency
    body = {"invoice_id": invoice_id}
    replay = store.lookup(idempotency_key, body)
    if replay is not None:
        return success(replay, idempotent_replay=True)

    invoice, entries = invoice_service.approve_invoice(session, invoice_id=invoice_id)
    data = {"invoice": serialize_invoice(invoice), "gl": serialize_gl_posting(entries)}
    store.save(idempotency_key, body, data)
    return success(data)


@router.get("/{invoice_id}")
def get_invoice(invoice_id: str, session: Session = Depends(get_session)):
    invoice = invoice_service.get_invoice(session, invoice_id=invoice_id)
    return success(serialize_invoice(invoice))
