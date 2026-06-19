"""Invoice business logic (REQUIREMENTS.md C10, C11).

Step 7 covers invoice *creation* (with the AP duplicate-payment guard and the one-invoice-
per-PO rule). The 3-way match (C11) is added in Step 8. Money is validated here so we can
return the specific ``INVALID_AMOUNT`` code.
"""
from __future__ import annotations

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.domain import money
from app.domain.enums import InvoiceStatus, POStatus
from app.domain.errors import AppError
from app.domain.models import Invoice, PurchaseOrder, Vendor


def get_invoice_or_404(db: Session, invoice_id: str) -> Invoice:
    inv = db.get(Invoice, invoice_id)
    if inv is None:
        raise AppError("INVOICE_NOT_FOUND", details={"invoice_id": invoice_id})
    return inv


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
    duplicate = (
        db.query(Invoice)
        .filter(
            Invoice.vendor_id == payload.vendor_id,
            func.lower(Invoice.invoice_number) == payload.invoice_number.lower(),
        )
        .first()
    )
    if duplicate is not None:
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
    except IntegrityError:
        # Backstop: the DB UNIQUE(vendor_id, invoice_number) caught a duplicate the code
        # check above missed (e.g. a concurrent insert). Translate to the clean 409 code
        # rather than letting it surface as a 500.
        db.rollback()
        raise AppError(
            "DUPLICATE_INVOICE",
            details={"vendor_id": payload.vendor_id, "invoice_number": payload.invoice_number},
        )
    db.refresh(invoice)
    return invoice
