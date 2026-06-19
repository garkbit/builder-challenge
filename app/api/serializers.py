"""Convert ORM objects into JSON-native dicts for the response envelope.

Centralizing serialization here (rather than inline in routers) keeps the transport layer
thin and guarantees one critical rule in one place: **money is always rendered to a 2-dp
string** via ``render_money`` — a raw ``Decimal`` never reaches the JSON encoder.
"""
from __future__ import annotations

from decimal import Decimal

from app.domain.enums import ReceiptStatus
from app.domain.money import render_money


def vendor_to_dict(v) -> dict:
    return {
        "id": v.id,
        "name": v.name,
        "payment_terms": v.payment_terms,
        "category": v.category.value,
        "is_active": v.is_active,
        # credit_limit / credit_hold are Stretch (S2) fields, but always present for a stable
        # shape; credit_limit is rendered as money when set.
        "credit_limit": render_money(v.credit_limit) if v.credit_limit is not None else None,
        "credit_hold": v.credit_hold,
    }


def sku_to_dict(s) -> dict:
    return {
        "sku": s.sku,
        "description": s.description,
        "default_unit_cost": render_money(s.default_unit_cost),
    }


def _receipt_status(qty_ordered: int, qty_received: int) -> ReceiptStatus:
    if qty_received <= 0:
        return ReceiptStatus.NOT_RECEIVED
    if qty_received >= qty_ordered:
        return ReceiptStatus.RECEIVED
    return ReceiptStatus.PARTIAL


def po_line_to_dict(line) -> dict:
    # Money math is done in Python with Decimal (never in SQL — see MoneyType warning in db.py).
    ordered_value = Decimal(line.qty_ordered) * line.unit_cost
    received_value = Decimal(line.qty_received) * line.unit_cost
    return {
        "po_line_id": line.po_line_id,
        "sku": line.sku,
        "description": line.description,
        "qty_ordered": line.qty_ordered,
        "qty_received": line.qty_received,
        "qty_outstanding": line.qty_ordered - line.qty_received,
        "unit_cost": render_money(line.unit_cost),
        "line_ordered_value": render_money(ordered_value),
        "line_received_value": render_money(received_value),
        "receipt_status": _receipt_status(line.qty_ordered, line.qty_received).value,
    }


def gl_entry_to_dict(entry) -> dict:
    return {
        "account_code": entry.account_code,
        "debit": render_money(entry.debit),
        "credit": render_money(entry.credit),
        "posted_at": entry.posted_at.isoformat(),
    }


def invoice_to_dict(inv) -> dict:
    return {
        "id": inv.id,
        "vendor_id": inv.vendor_id,
        "po_id": inv.po_id,
        "invoice_number": inv.invoice_number,
        "amount": render_money(inv.amount),
        "status": inv.status.value,
        # Empty until the invoice is approved (C12); always present for a stable shape.
        "gl_entries": [gl_entry_to_dict(e) for e in inv.gl_entries],
    }


def po_to_dict(po) -> dict:
    """Full PO detail (C9): header, money totals, and per-line receipt status."""
    lines = list(po.line_items)
    ordered = sum((Decimal(l.qty_ordered) * l.unit_cost for l in lines), Decimal("0"))
    received = sum((Decimal(l.qty_received) * l.unit_cost for l in lines), Decimal("0"))
    return {
        "id": po.id,
        "vendor": {"id": po.vendor.id, "name": po.vendor.name},
        "status": po.status.value,
        "created_at": po.created_at.isoformat(),
        "ordered_value": render_money(ordered),
        "received_value": render_money(received),
        "outstanding_value": render_money(ordered - received),
        "line_items": [po_line_to_dict(l) for l in lines],
    }
