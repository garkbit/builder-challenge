"""
Purchase-order business logic. Transport-agnostic: functions take a Session plus typed
inputs and either return ORM objects or raise a DomainError. No HTTP concepts in here, so the
agent wrapper can reuse these directly.

The receive flow is the highest-risk path: it must never let cumulative received quantity
exceed the ordered quantity (that would let us pay for goods we never got). It validates the
whole request before applying anything, and the caller runs it in one transaction, so a
receipt either fully applies or not at all.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Sequence

from sqlalchemy.orm import Session

from app.domain.enums import POStatus
from app.domain.errors import (
    InvalidState,
    LineNotInPO,
    PONotFound,
    ReceiveExceedsOrdered,
    ValidationError,
    VendorInactive,
    VendorNotFound,
)
from app.domain.models import (
    GoodsReceipt,
    GoodsReceiptLine,
    POLineItem,
    PurchaseOrder,
    Vendor,
)
from app.infra.ids import new_id


# Small input value objects keep the service decoupled from the Pydantic request DTOs.
@dataclass(frozen=True)
class POLineInput:
    sku: str
    description: str
    qty_ordered: int
    unit_cost: Decimal


@dataclass(frozen=True)
class ReceiptLineInput:
    line_id: str
    qty_received: int


def _get_po(session: Session, po_id: str) -> PurchaseOrder:
    po = session.get(PurchaseOrder, po_id)
    if po is None:
        raise PONotFound(po_id)
    return po


def create_po(
    session: Session, *, vendor_id: str, lines: Sequence[POLineInput]
) -> PurchaseOrder:
    """Create a DRAFT purchase order against an active vendor with at least one line."""
    vendor = session.get(Vendor, vendor_id)
    if vendor is None:
        raise VendorNotFound(vendor_id)
    if not vendor.is_active:
        raise VendorInactive(vendor_id)
    # Defence in depth: the DTO already enforces >=1 line, but the service must not trust callers.
    if not lines:
        raise ValidationError("A purchase order needs at least one line item.")

    po = PurchaseOrder(id=new_id("po"), status=POStatus.DRAFT)
    po.vendor = vendor  # sets vendor_id and makes vendor_name available without a re-query
    for line in lines:
        po.lines.append(
            POLineItem(
                id=new_id("pol"),
                sku=line.sku,
                description=line.description,
                qty_ordered=line.qty_ordered,
                qty_received=0,
                unit_cost=line.unit_cost,
            )
        )
    session.add(po)
    session.flush()
    return po


def submit_po(session: Session, *, po_id: str) -> PurchaseOrder:
    """Release a DRAFT purchase order for fulfilment (DRAFT -> SUBMITTED)."""
    po = _get_po(session, po_id)
    if po.status != POStatus.DRAFT:
        raise InvalidState(
            entity="purchase_order",
            entity_id=po_id,
            current=po.status.value,
            action="submit",
            allowed_from=[POStatus.DRAFT.value],
        )
    po.status = POStatus.SUBMITTED
    return po


def receive_po(
    session: Session,
    *,
    po_id: str,
    received_by: str,
    lines: Sequence[ReceiptLineInput],
) -> tuple[PurchaseOrder, GoodsReceipt]:
    """
    Record a goods receipt (supports partial receipt). Flips the PO to RECEIVED once every
    line is fully received. Rejects any receipt that would push a line past its ordered qty.
    """
    po = _get_po(session, po_id)
    if po.status != POStatus.SUBMITTED:
        # Goods can only be received against a submitted (and not-yet-fully-received) PO.
        raise InvalidState(
            entity="purchase_order",
            entity_id=po_id,
            current=po.status.value,
            action="receive",
            allowed_from=[POStatus.SUBMITTED.value],
        )

    lines_by_id = {line.id: line for line in po.lines}

    # Pass 1: validate membership and aggregate the quantity requested per line. Aggregating
    # first means a request that lists the same line twice is checked against the real total.
    planned: dict[str, int] = {}
    for incoming in lines:
        line = lines_by_id.get(incoming.line_id)
        if line is None:
            raise LineNotInPO(line_id=incoming.line_id, po_id=po_id)
        planned[incoming.line_id] = planned.get(incoming.line_id, 0) + incoming.qty_received

    # Pass 2: ensure no line is over-received. Nothing has been mutated yet at this point.
    for line_id, total in planned.items():
        line = lines_by_id[line_id]
        if line.qty_received + total > line.qty_ordered:
            raise ReceiveExceedsOrdered(
                line_id=line_id,
                sku=line.sku,
                qty_ordered=line.qty_ordered,
                qty_received=line.qty_received,
                attempted=total,
            )

    # Pass 3: apply. Update running totals and record the receipt event.
    receipt = GoodsReceipt(id=new_id("gr"), po_id=po_id, received_by=received_by)
    for line_id, total in planned.items():
        line = lines_by_id[line_id]
        line.qty_received += total
        receipt.lines.append(
            GoodsReceiptLine(id=new_id("grl"), po_line_id=line_id, qty_received=total)
        )
    session.add(receipt)

    # The PO is fully received only when every line has reached its ordered quantity.
    if all(line.qty_received == line.qty_ordered for line in po.lines):
        po.status = POStatus.RECEIVED

    session.flush()
    return po, receipt


def get_po(session: Session, *, po_id: str) -> PurchaseOrder:
    return _get_po(session, po_id)
