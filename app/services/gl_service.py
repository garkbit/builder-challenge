"""
General-ledger posting.

When a matched invoice is approved we record the cost and the liability using double-entry
bookkeeping (decision 1.1 — standard direction):

    Debit  Expense account (chosen by the vendor's category)   <- the cost we incurred
    Credit AP Control (2000)                                    <- the money we now owe

"Double-entry" means every transaction has equal debits and credits, so the books always
balance. We build exactly two lines that each total the invoice amount and assert the balance
before returning — an unbalanced posting is a programming error, never something we persist.
"""
from __future__ import annotations

from decimal import Decimal

from app.domain.accounts import AP_CONTROL_ACCOUNT, expense_account_for
from app.domain.errors import InternalError
from app.domain.models import GLEntry, Invoice
from app.domain.money import quantize_money
from app.infra.ids import new_id

ZERO = Decimal("0.00")


def build_gl_entries(invoice: Invoice) -> list[GLEntry]:
    """
    Construct the (unsaved) balanced GL lines for approving this invoice.

    The caller attaches them to the invoice and commits. `invoice.vendor.category` decides the
    expense account; an unknown/missing category falls back to 5090 rather than failing.
    """
    amount = quantize_money(invoice.amount)
    category = invoice.vendor.category if invoice.vendor else None
    expense_account = expense_account_for(category)

    debit_line = GLEntry(
        id=new_id("gl"),
        account_code=expense_account,
        debit=amount,
        credit=ZERO,
    )
    credit_line = GLEntry(
        id=new_id("gl"),
        account_code=AP_CONTROL_ACCOUNT,
        debit=ZERO,
        credit=amount,
    )
    entries = [debit_line, credit_line]
    _assert_balanced(entries, amount)
    return entries


def _assert_balanced(entries: list[GLEntry], amount: Decimal) -> None:
    """Guard the core invariant: total debits == total credits == the invoice amount."""
    total_debit = sum((entry.debit for entry in entries), ZERO)
    total_credit = sum((entry.credit for entry in entries), ZERO)
    if total_debit != total_credit or total_debit != quantize_money(amount):
        # This can only happen if the construction logic above is wrong; never persist it.
        raise InternalError("GL entries do not balance.")
