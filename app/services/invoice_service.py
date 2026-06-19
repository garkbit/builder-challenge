"""
Invoice business logic: create a PENDING invoice against a PO, and run the 3-way match.
Transport-agnostic, like the PO service. The actual match arithmetic lives in `matching.py`;
this module orchestrates lookups, coherence checks, and state transitions.
"""
from __future__ import annotations

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.enums import InvoiceStatus
from app.domain.errors import (
    DuplicateInvoiceNumber,
    InvoiceNotFound,
    InvoiceNotMatchable,
    InvoiceNotMatched,
    MatchAmountExceedsReceived,
    PartialReceiptPending,
    PONotFound,
    VendorMismatch,
    VendorNotFound,
)
from app.domain.models import GLEntry, Invoice, PurchaseOrder, Vendor
from app.infra.ids import new_id
from app.services import gl_service, matching
from app.services.matching import MatchResult


def _get_invoice(session: Session, invoice_id: str) -> Invoice:
    invoice = session.get(Invoice, invoice_id)
    if invoice is None:
        raise InvoiceNotFound(invoice_id)
    return invoice


def create_invoice(
    session: Session,
    *,
    vendor_id: str,
    po_id: str,
    invoice_number: str,
    amount: Decimal,
) -> Invoice:
    """Create a PENDING invoice linked to a PO, enforcing vendor/PO coherence and uniqueness."""
    po = session.get(PurchaseOrder, po_id)
    if po is None:
        raise PONotFound(po_id)

    vendor = session.get(Vendor, vendor_id)
    if vendor is None:
        raise VendorNotFound(vendor_id)

    # The invoice's vendor must be the PO's vendor — otherwise we'd be matching unrelated docs.
    if po.vendor_id != vendor_id:
        raise VendorMismatch(invoice_vendor_id=vendor_id, po_vendor_id=po.vendor_id, po_id=po_id)

    # Reject a repeat invoice number for this vendor before the DB unique constraint would.
    existing = session.scalar(
        select(Invoice).where(
            Invoice.vendor_id == vendor_id, Invoice.invoice_number == invoice_number
        )
    )
    if existing is not None:
        raise DuplicateInvoiceNumber(vendor_id=vendor_id, invoice_number=invoice_number)

    invoice = Invoice(
        id=new_id("inv"),
        vendor_id=vendor_id,
        po_id=po_id,
        invoice_number=invoice_number,
        amount=amount,
        status=InvoiceStatus.PENDING,
    )
    session.add(invoice)
    session.flush()
    return invoice


def match_invoice(session: Session, *, invoice_id: str) -> tuple[Invoice, MatchResult]:
    """
    Run the 3-way match. On success PENDING -> MATCHED. On failure the invoice is unchanged and
    a typed error is raised (block on partial receipt; reject if amount exceeds received value).
    """
    invoice = _get_invoice(session, invoice_id)
    if invoice.status != InvoiceStatus.PENDING:
        raise InvoiceNotMatchable(invoice_id=invoice_id, current=invoice.status.value)

    po = invoice.purchase_order
    result = matching.evaluate_match(po, invoice.amount)
    blocker = matching.match_blocker(result)
    if blocker == matching.PARTIAL:
        raise PartialReceiptPending(po_id=po.id, outstanding=result.outstanding)
    if blocker == matching.EXCEEDS:
        raise MatchAmountExceedsReceived(
            invoice_id=invoice.id,
            invoice_amount=invoice.amount,
            received_value=result.received_value,
        )

    invoice.status = InvoiceStatus.MATCHED
    session.flush()
    return invoice, result


def approve_invoice(session: Session, *, invoice_id: str) -> tuple[Invoice, list[GLEntry]]:
    """
    Approve a MATCHED invoice and post balanced GL entries (MATCHED -> APPROVED).
    Rejects anything not in MATCHED status, so an unmatched invoice can never be posted, and a
    re-approve cannot create a second set of GL entries.
    """
    invoice = _get_invoice(session, invoice_id)
    if invoice.status != InvoiceStatus.MATCHED:
        raise InvoiceNotMatched(invoice_id=invoice_id, current=invoice.status.value)

    entries = gl_service.build_gl_entries(invoice)
    # Attaching to the relationship sets each entry's invoice_id and persists via cascade.
    for entry in entries:
        invoice.gl_entries.append(entry)
    invoice.status = InvoiceStatus.APPROVED
    session.flush()
    return invoice, entries


def get_invoice(session: Session, *, invoice_id: str) -> Invoice:
    return _get_invoice(session, invoice_id)
