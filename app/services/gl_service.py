"""GL posting on invoice approval (REQUIREMENTS.md C12).

When a MATCHED invoice is approved we record the accounting impact as a balanced double-entry
posting and close the PO. Per decision 1.1 we post **GAAP-compliant** (the reverse of the
brief's literal text):

    Debit  <Expense account for the vendor's category>   <amount>
    Credit AP Control (2000)                              <amount>

(Approving a bill increases what we owe, so we *credit* the AP liability and *debit* the
expense.) The whole thing — invoice -> APPROVED, the two GL entries, PO -> CLOSED — happens in
one transaction, so it is all-or-nothing.
"""
from __future__ import annotations

from decimal import Decimal

from sqlalchemy.orm import Session

from app.domain.enums import InvoiceStatus, POStatus
from app.domain.errors import AppError
from app.domain.models import Account, GLEntry, Invoice
from app.seed import AP_CONTROL_ACCOUNT, CATEGORY_TO_EXPENSE_ACCOUNT
from app.services.invoice_service import get_invoice_or_404

_ZERO = Decimal("0.00")


def approve_invoice(db: Session, invoice_id: str) -> tuple[Invoice, bool]:
    """Approve a MATCHED invoice and post balanced GL entries. Returns ``(invoice, was_noop)``.

    Rejections: a non-MATCHED invoice -> INVOICE_NOT_MATCHED (covers PENDING and anything
    else). Re-approving an already-APPROVED invoice is an idempotent no-op (entries are not
    posted again).
    """
    inv = get_invoice_or_404(db, invoice_id)

    if inv.status == InvoiceStatus.APPROVED:
        # Idempotent no-op: the entries were posted and the PO closed on the first approve.
        return inv, True
    if inv.status != InvoiceStatus.MATCHED:
        raise AppError("INVOICE_NOT_MATCHED", details={"status": inv.status.value})

    vendor = inv.vendor
    expense_code = CATEGORY_TO_EXPENSE_ACCOUNT.get(vendor.category)
    if expense_code is None or db.get(Account, expense_code) is None:
        # Defensive: seed data maps every category to an account, so this should never fire.
        raise AppError("NO_EXPENSE_ACCOUNT_FOR_CATEGORY", details={"category": vendor.category.value})
    # The AP control account must also exist. Check it explicitly so a misconfigured chart of
    # accounts fails as a clear (server-side) error rather than a raw FK IntegrityError 500.
    if db.get(Account, AP_CONTROL_ACCOUNT) is None:
        raise AppError(
            "INTERNAL_ERROR",
            details={"reason": f"AP control account {AP_CONTROL_ACCOUNT} is not configured"},
        )

    amount = inv.amount  # exact Decimal at 2 dp

    # GAAP: debit the expense account, credit AP Control. The unused side of each entry is 0.00.
    entries = [
        GLEntry(invoice_id=inv.id, account_code=expense_code, debit=amount, credit=_ZERO),
        GLEntry(invoice_id=inv.id, account_code=AP_CONTROL_ACCOUNT, debit=_ZERO, credit=amount),
    ]

    # Balance invariant (GUARDRAILS G1): debits must equal credits must equal the amount.
    # This is guaranteed by construction; the check is a fail-loud backstop against a future
    # bug — we refuse to post an unbalanced set of entries.
    total_debit = sum((e.debit for e in entries), Decimal("0"))
    total_credit = sum((e.credit for e in entries), Decimal("0"))
    if not (total_debit == total_credit == amount):
        raise AppError(
            "INTERNAL_ERROR",
            details={"reason": "GL entries do not balance", "debit": str(total_debit), "credit": str(total_credit)},
        )

    # Atomic: status, GL entries, and PO close all commit together (or none do).
    db.add_all(entries)
    inv.status = InvoiceStatus.APPROVED
    inv.purchase_order.status = POStatus.CLOSED
    db.commit()
    db.refresh(inv)
    return inv, False
