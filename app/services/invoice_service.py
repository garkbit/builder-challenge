"""Invoice business logic (REQUIREMENTS.md C10, C11).

Step 7 covers invoice *creation* (with the AP duplicate-payment guard and the one-invoice-
per-PO rule). The 3-way match (C11) is added in Step 8. Money is validated here so we can
return the specific ``INVALID_AMOUNT`` code.
"""
from __future__ import annotations

from decimal import Decimal

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.domain import money
from app.domain.enums import InvoiceStatus, POStatus
from app.domain.errors import AppError
from app.domain.models import Invoice, PurchaseOrder, Vendor
from app.domain.state_machine import INVOICE_TRANSITIONS, assert_transition


def get_invoice_or_404(db: Session, invoice_id: str) -> Invoice:
    inv = db.get(Invoice, invoice_id)
    if inv is None:
        raise AppError("INVOICE_NOT_FOUND", details={"invoice_id": invoice_id})
    return inv


def _existing_duplicate_invoice(db: Session, vendor_id: str, invoice_number: str) -> Invoice | None:
    """Return an existing invoice with the same (vendor, invoice_number) — compared
    case-insensitively — or None. Extracted so the duplicate check lives in one place and so a
    test can simulate the race window (this returning None while the row actually exists)."""
    return (
        db.query(Invoice)
        .filter(
            Invoice.vendor_id == vendor_id,
            func.lower(Invoice.invoice_number) == invoice_number.lower(),
        )
        .first()
    )


def _is_duplicate_invoice_violation(exc: IntegrityError) -> bool:
    """True only if an IntegrityError is the (vendor_id, invoice_number) UNIQUE violation — so
    we never mislabel an *unrelated* integrity error (e.g. a foreign-key race) as a duplicate.

    SQLite reports the offending *columns* rather than the constraint name, so we match on the
    column signature; we also accept the constraint name (``uq_vendor_invoice_number``) for
    other databases that surface it."""
    msg = str(getattr(exc, "orig", exc))
    return (
        ("UNIQUE constraint failed" in msg and "invoice_number" in msg)
        or "uq_vendor_invoice_number" in msg
    )


def create_invoice(db: Session, payload) -> Invoice:
    """Create a PENDING invoice against a PO. See REQUIREMENTS.md C10 for the rules.

    Check order is deliberate: resource existence (404s) and amount validity first; then the
    vendor/PO consistency and invoiceability; then the duplicate-payment guard, and finally
    one-invoice-per-PO. (DUPLICATE_INVOICE is checked *before* PO_ALREADY_INVOICED so a
    repeated invoice number reports the duplicate even on an already-invoiced PO.)
    """
    # Amount validity (finite, > 0, <= 2 dp, within bounds).
    if not money.is_valid_amount(payload.amount):
        raise AppError("INVALID_AMOUNT", details={"amount": str(payload.amount)})

    vendor = db.get(Vendor, payload.vendor_id)
    if vendor is None:
        raise AppError("VENDOR_NOT_FOUND", details={"vendor_id": payload.vendor_id})
    po = db.get(PurchaseOrder, payload.po_id)
    if po is None:
        raise AppError("PO_NOT_FOUND", details={"po_id": payload.po_id})

    # The invoice's vendor must be the PO's vendor.
    if po.vendor_id != payload.vendor_id:
        raise AppError(
            "VENDOR_PO_MISMATCH",
            details={"invoice_vendor": payload.vendor_id, "po_vendor": po.vendor_id},
        )

    # The PO must be at least SUBMITTED (a DRAFT PO is not yet invoiceable). Full receipt is
    # enforced later at match time, so SUBMITTED is sufficient here.
    if po.status == POStatus.DRAFT:
        raise AppError("PO_NOT_INVOICEABLE", details={"po_status": po.status.value})

    # Duplicate-payment guard: (vendor, invoice_number) must be unique. Compared
    # case-insensitively (and on the trimmed number, per the schema) so a re-sent bill with
    # stray casing/whitespace can't sneak a second payment through. Checked BEFORE the
    # one-invoice-per-PO rule (precedence, REQUIREMENTS.md C10).
    if _existing_duplicate_invoice(db, payload.vendor_id, payload.invoice_number) is not None:
        raise AppError(
            "DUPLICATE_INVOICE",
            details={"vendor_id": payload.vendor_id, "invoice_number": payload.invoice_number},
        )

    # One invoice per PO in this build.
    existing_for_po = db.query(Invoice).filter(Invoice.po_id == po.id).first()
    if existing_for_po is not None:
        raise AppError("PO_ALREADY_INVOICED", details={"po_id": po.id, "existing_invoice_id": existing_for_po.id})

    invoice = Invoice(
        vendor_id=payload.vendor_id,
        po_id=po.id,
        invoice_number=payload.invoice_number,
        amount=money.quantize_money(payload.amount),  # store normalized to 2 dp
        status=InvoiceStatus.PENDING,
    )
    db.add(invoice)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        # Backstop: the DB UNIQUE(vendor_id, invoice_number) caught a duplicate the code check
        # above missed (e.g. a concurrent insert). Translate ONLY that specific violation to
        # the clean 409 code. Any *other* integrity error (e.g. an unexpected FK race) is
        # re-raised — it must NOT be mislabeled as a duplicate; it surfaces as INTERNAL_ERROR
        # via the trace middleware's catch-all (a clean envelope, not a raw 500).
        if _is_duplicate_invoice_violation(exc):
            raise AppError(
                "DUPLICATE_INVOICE",
                details={"vendor_id": payload.vendor_id, "invoice_number": payload.invoice_number},
            )
        raise
    db.refresh(invoice)
    return invoice


def received_goods_value(po: PurchaseOrder) -> Decimal:
    """Total value of goods actually received on a PO = Σ (qty_received × unit_cost).

    Computed in Python with Decimal — never in SQL — because money is stored as TEXT and SQL
    aggregation/comparison on it would be lexicographic (see MoneyType warning in db.py)."""
    total = Decimal("0")
    for line in po.line_items:
        total += Decimal(line.qty_received) * line.unit_cost
    return total


def match_invoice(db: Session, invoice_id: str) -> tuple[Invoice, bool]:
    """3-way match (REQUIREMENTS.md C11). Returns ``(invoice, was_noop)``.

    This is the core overpayment control. With goods fully received (partial receipts BLOCK
    the match), the invoice amount must EXACTLY equal the received goods value:
      - amount  >  received  -> AMOUNT_EXCEEDS_RECEIVED (the overpayment guard)
      - amount  <  received  -> AMOUNT_BELOW_RECEIVED (under-billing would understate expense)
      - amount  == received  -> MATCHED
    Re-matching an already-MATCHED invoice is an idempotent no-op; APPROVED/PAID is illegal.
    """
    inv = get_invoice_or_404(db, invoice_id)

    if inv.status == InvoiceStatus.MATCHED:
        return inv, True  # natural idempotent no-op
    if inv.status != InvoiceStatus.PENDING:
        # APPROVED / PAID -> illegal transition back to MATCHED.
        assert_transition(INVOICE_TRANSITIONS, inv.status, InvoiceStatus.MATCHED)

    po = inv.purchase_order

    # Block if any line is not fully received (decision 1.2: a partial receipt BLOCKS the
    # match). The shortfalls let an agent build the corrective receive call from the error.
    shortfalls = [
        {
            "po_line_id": line.po_line_id,
            "sku": line.sku,
            "qty_ordered": line.qty_ordered,
            "qty_received": line.qty_received,
            "qty_outstanding": line.qty_ordered - line.qty_received,
        }
        for line in po.line_items
        if line.qty_received < line.qty_ordered
    ]
    if shortfalls:
        raise AppError("RECEIPT_INCOMPLETE", details={"shortfalls": shortfalls})

    received = received_goods_value(po)
    amount = inv.amount  # already a Decimal, stored at 2 dp

    if amount > received:
        raise AppError(
            "AMOUNT_EXCEEDS_RECEIVED",
            details={"invoice_amount": money.render_money(amount), "received_goods_value": money.render_money(received)},
        )
    if amount < received:
        raise AppError(
            "AMOUNT_BELOW_RECEIVED",
            details={"invoice_amount": money.render_money(amount), "received_goods_value": money.render_money(received)},
        )

    inv.status = InvoiceStatus.MATCHED
    db.commit()
    db.refresh(inv)
    return inv, False
