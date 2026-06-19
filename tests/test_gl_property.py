"""
Property test for the GL-balances invariant (guardrails I2).

For any invoice amount and any vendor category, the generated posting must have equal total
debits and credits, both equal to the amount, with the expense account chosen by category.
"""
from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

from hypothesis import given, strategies as st

from app.domain.accounts import AP_CONTROL_ACCOUNT, expense_account_for
from app.domain.enums import VendorCategory
from app.services.gl_service import build_gl_entries


@given(
    amount_cents=st.integers(min_value=1, max_value=9_999_999_99),
    category=st.sampled_from(list(VendorCategory)),
)
def test_gl_always_balances(amount_cents, category):
    amount = Decimal(amount_cents) / Decimal(100)
    invoice = SimpleNamespace(
        id="inv_x", amount=amount, vendor=SimpleNamespace(category=category)
    )

    entries = build_gl_entries(invoice)

    total_debit = sum((e.debit for e in entries), Decimal("0"))
    total_credit = sum((e.credit for e in entries), Decimal("0"))
    assert total_debit == total_credit == amount.quantize(Decimal("0.01"))

    # Exactly one debit line (the expense account) and one credit line (AP Control).
    debits = [e for e in entries if e.debit > 0]
    credits = [e for e in entries if e.credit > 0]
    assert len(debits) == 1 and len(credits) == 1
    assert debits[0].account_code == expense_account_for(category)
    assert credits[0].account_code == AP_CONTROL_ACCOUNT
