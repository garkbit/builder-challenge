"""
HTTP transport for the purchase-order lifecycle.

Each handler does the same small dance: check the idempotency store, call exactly one service
method, serialize, remember the result for idempotent replays, and wrap it in the envelope.
No business rules live here.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Header, Request
from sqlalchemy.orm import Session

from app.infra.db import get_session
from app.schemas.common import success
from app.schemas.po import (
    CreatePORequest,
    ReceiveRequest,
    serialize_po,
    serialize_receipt,
)
from app.services import po_service

router = APIRouter(prefix="/purchase-orders", tags=["purchase-orders"])

# FastAPI dependency declaration for the optional idempotency header, declared once.
IdempotencyKey = Header(default=None, alias="Idempotency-Key")


@router.post("", status_code=201)
def create_purchase_order(
    payload: CreatePORequest,
    request: Request,
    session: Session = Depends(get_session),
    idempotency_key: Optional[str] = IdempotencyKey,
):
    store = request.app.state.idempotency
    body = payload.model_dump()
    replay = store.lookup(idempotency_key, body)
    if replay is not None:
        return success(replay, status_code=201, idempotent_replay=True)

    lines = [
        po_service.POLineInput(
            sku=line.sku,
            description=line.description,
            qty_ordered=line.qty_ordered,
            unit_cost=line.unit_cost,
        )
        for line in payload.lines
    ]
    po = po_service.create_po(session, vendor_id=payload.vendor_id, lines=lines)
    data = serialize_po(po)
    store.save(idempotency_key, body, data)
    return success(data, status_code=201)


@router.post("/{po_id}/submit")
def submit_purchase_order(
    po_id: str,
    request: Request,
    session: Session = Depends(get_session),
    idempotency_key: Optional[str] = IdempotencyKey,
):
    store = request.app.state.idempotency
    body = {"po_id": po_id}
    replay = store.lookup(idempotency_key, body)
    if replay is not None:
        return success(replay, idempotent_replay=True)

    po = po_service.submit_po(session, po_id=po_id)
    data = serialize_po(po)
    store.save(idempotency_key, body, data)
    return success(data)


@router.post("/{po_id}/receive", status_code=201)
def receive_goods(
    po_id: str,
    payload: ReceiveRequest,
    request: Request,
    session: Session = Depends(get_session),
    idempotency_key: Optional[str] = IdempotencyKey,
):
    store = request.app.state.idempotency
    body = {"po_id": po_id, **payload.model_dump()}
    replay = store.lookup(idempotency_key, body)
    if replay is not None:
        return success(replay, status_code=201, idempotent_replay=True)

    receipt_lines = [
        po_service.ReceiptLineInput(line_id=line.line_id, qty_received=line.qty_received)
        for line in payload.lines
    ]
    po, receipt = po_service.receive_po(
        session, po_id=po_id, received_by=payload.received_by, lines=receipt_lines
    )
    data = serialize_po(po)
    data["goods_receipt"] = serialize_receipt(receipt)
    store.save(idempotency_key, body, data)
    return success(data, status_code=201)


@router.get("/{po_id}")
def get_purchase_order(po_id: str, session: Session = Depends(get_session)):
    po = po_service.get_po(session, po_id=po_id)
    return success(serialize_po(po))
