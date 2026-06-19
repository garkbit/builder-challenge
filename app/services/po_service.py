"""Purchase-order business logic (REQUIREMENTS.md C6, C7).

This is the service layer: it enforces the business rules and invariants and knows nothing
about HTTP. It raises ``AppError`` with specific machine codes; the transport layer renders
them. Money validation lives here so we can return the precise ``INVALID_UNIT_COST`` code.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.domain import money
from app.domain.enums import POStatus
from app.domain.errors import AppError
from app.domain.limits import MAX_QTY
from app.domain.models import POLineItem, PurchaseOrder, Vendor
from app.domain.state_machine import PO_TRANSITIONS, assert_transition


def create_po(db: Session, payload) -> PurchaseOrder:
    """Create a DRAFT purchase order from a validated ``POCreate`` payload.

    Rejections (each with its specific code): unknown vendor, inactive vendor, no line items,
    non-positive quantity, invalid unit cost. Nothing is written if any line is invalid — the
    whole create is one transaction (commit happens only after all lines pass).
    """
    vendor = db.get(Vendor, payload.vendor_id)
    if vendor is None:
        raise AppError("VENDOR_NOT_FOUND", details={"vendor_id": payload.vendor_id})
    if not vendor.is_active:
        raise AppError("VENDOR_INACTIVE", details={"vendor_id": vendor.id})
    if not payload.line_items:
        raise AppError("PO_NO_LINE_ITEMS")

    po = PurchaseOrder(vendor_id=vendor.id, status=POStatus.DRAFT)
    for position, line in enumerate(payload.line_items):
        # Quantity: positive and within a sane bound (an unbounded qty would crash the DB
        # layer and produce an unbounded line value downstream).
        if line.qty_ordered <= 0 or line.qty_ordered > MAX_QTY:
            raise AppError(
                "INVALID_QUANTITY",
                details={"sku": line.sku, "qty_ordered": line.qty_ordered, "max": MAX_QTY},
            )
        # Unit cost: finite, > 0, <= 2 dp, and within MAX_AMOUNT (is_valid_amount covers all).
        if not money.is_valid_amount(line.unit_cost):
            raise AppError(
                "INVALID_UNIT_COST",
                details={"sku": line.sku, "unit_cost": str(line.unit_cost)},
            )
        try:
            unit_cost = money.quantize_money(line.unit_cost)  # store normalized to 2 dp
        except money.MoneyError:  # belt-and-suspenders: any residual oversize -> clean 422
            raise AppError("INVALID_UNIT_COST", details={"sku": line.sku, "unit_cost": str(line.unit_cost)})
        po.line_items.append(
            POLineItem(
                position=position,
                sku=line.sku,
                description=line.description,
                qty_ordered=line.qty_ordered,
                unit_cost=unit_cost,
                qty_received=0,
            )
        )

    db.add(po)
    # No try/except here on purpose: PurchaseOrder has no business UNIQUE constraint (its id is
    # a generated key), so the only way commit could raise IntegrityError is an unexpected FK
    # race (e.g. the vendor deleted after the existence check above). There is no specific
    # business code for that, so we let it surface as INTERNAL_ERROR via the trace middleware's
    # catch-all (a clean envelope) — which is the correct treatment for an unexpected conflict.
    # Only the invoice (vendor, invoice_number) UNIQUE maps to a specific code; see
    # invoice_service.create_invoice for that translation.
    db.commit()
    db.refresh(po)
    return po


def get_po_or_404(db: Session, po_id: str) -> PurchaseOrder:
    """Fetch a PO by id or raise ``PO_NOT_FOUND``. Shared by several endpoints."""
    po = db.get(PurchaseOrder, po_id)
    if po is None:
        raise AppError("PO_NOT_FOUND", details={"po_id": po_id})
    return po


def submit_po(db: Session, po_id: str) -> tuple[PurchaseOrder, bool]:
    """Move a PO ``DRAFT -> SUBMITTED`` (REQUIREMENTS.md C7). Returns ``(po, was_noop)``.

    Idempotent: re-submitting an already-``SUBMITTED`` PO is a no-op (returns the current
    state with ``was_noop=True``), not an error. Any other status (``RECEIVED``/``CLOSED``)
    is an illegal transition and is rejected with ``INVALID_STATE_TRANSITION``.
    """
    po = get_po_or_404(db, po_id)
    if po.status == POStatus.SUBMITTED:
        return po, True  # natural idempotent no-op
    # DRAFT -> SUBMITTED is allowed; RECEIVED/CLOSED raise INVALID_STATE_TRANSITION.
    assert_transition(PO_TRANSITIONS, po.status, POStatus.SUBMITTED)
    po.status = POStatus.SUBMITTED
    db.commit()
    db.refresh(po)
    return po, False
