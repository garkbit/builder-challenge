"""Goods-receipt business logic (REQUIREMENTS.md C8).

Records what physically arrived against a SUBMITTED purchase order. Supports partial and
repeated receipts; the per-line ``qty_received`` accumulates and can never exceed
``qty_ordered``. The whole receipt is atomic: we validate every line first, and only then
write — so a single bad line means nothing is persisted.
"""
from __future__ import annotations

from collections import defaultdict

from sqlalchemy.orm import Session

from app.domain.enums import POStatus
from app.domain.errors import AppError
from app.domain.limits import MAX_QTY
from app.domain.models import GoodsReceipt, GoodsReceiptLineItem, POLineItem, PurchaseOrder
from app.services.po_service import get_po_or_404


def _resolve_line(item, lines_by_id: dict, lines_by_sku: dict) -> POLineItem:
    """Map one receipt line to exactly one PO line, by po_line_id (preferred) or unique sku."""
    if item.po_line_id is not None:
        line = lines_by_id.get(item.po_line_id)
        if line is None:
            raise AppError("LINE_NOT_ON_PO", details={"po_line_id": item.po_line_id})
        return line
    candidates = lines_by_sku.get(item.sku, [])
    if not candidates:
        raise AppError("LINE_NOT_ON_PO", details={"sku": item.sku})
    if len(candidates) > 1:
        # Ambiguous: the SKU is on multiple lines, so we can't tell which to receive.
        raise AppError(
            "AMBIGUOUS_SKU_LINE",
            details={"sku": item.sku, "candidates": [c.po_line_id for c in candidates]},
        )
    return candidates[0]


def receive_goods(db: Session, po_id: str, payload) -> PurchaseOrder:
    po = get_po_or_404(db, po_id)

    # Status gate FIRST (precedence): only a SUBMITTED PO is receivable. Once RECEIVED/CLOSED
    # (or still DRAFT) any receive is an illegal transition — not re-reported as a qty error.
    if po.status != POStatus.SUBMITTED:
        raise AppError(
            "INVALID_STATE_TRANSITION",
            details={"current_status": po.status.value, "required_status": "SUBMITTED"},
        )

    lines_by_id = {line.po_line_id: line for line in po.line_items}
    lines_by_sku: dict[str, list[POLineItem]] = defaultdict(list)
    for line in po.line_items:
        lines_by_sku[line.sku].append(line)

    # --- Validate everything in memory before writing (atomic all-or-nothing). ---
    resolved: list[tuple[POLineItem, int]] = []
    additions: dict[str, int] = defaultdict(int)  # po_line_id -> qty added by THIS receipt
    for item in payload.line_items:
        if item.qty_received <= 0 or item.qty_received > MAX_QTY:
            raise AppError(
                "INVALID_QUANTITY", details={"qty_received": item.qty_received, "max": MAX_QTY}
            )
        line = _resolve_line(item, lines_by_id, lines_by_sku)
        additions[line.po_line_id] += item.qty_received
        resolved.append((line, item.qty_received))

    # Cumulative cap: existing received + everything this receipt adds must not exceed ordered.
    for po_line_id, add_qty in additions.items():
        line = lines_by_id[po_line_id]
        if line.qty_received + add_qty > line.qty_ordered:
            raise AppError(
                "QTY_EXCEEDS_ORDERED",
                details={
                    "po_line_id": po_line_id,
                    "sku": line.sku,
                    "ordered": line.qty_ordered,
                    "already_received": line.qty_received,
                    "attempted": add_qty,
                },
            )

    # --- All valid: apply. ---
    receipt = GoodsReceipt(po_id=po.id, received_by=payload.received_by)
    for line, qty in resolved:
        receipt.line_items.append(GoodsReceiptLineItem(po_line_id=line.po_line_id, qty_received=qty))
        line.qty_received += qty
    db.add(receipt)

    # When every line is fully received, the PO is RECEIVED; otherwise it stays SUBMITTED.
    if all(line.qty_received >= line.qty_ordered for line in po.line_items):
        po.status = POStatus.RECEIVED

    db.commit()
    db.refresh(po)
    return po
