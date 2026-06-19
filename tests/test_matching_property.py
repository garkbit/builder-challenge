"""
Property test for the no-overpayment invariant (guardrails I4).

We build random purchase orders (mix of fully/partially received lines) and random invoice
amounts, then assert the pure match rule passes if and only if the PO is fully received AND the
invoice does not exceed the received value. This pins the financial heart against off-by-one and
float-vs-Decimal mistakes far more thoroughly than hand-picked examples.
"""
from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

from hypothesis import given, strategies as st

from app.services.matching import evaluate_match, match_blocker

# A line: ordered qty, received qty (0..ordered), unit cost in cents to stay exact.
_line = st.builds(
    lambda ordered, received_frac, cost_cents: SimpleNamespace(
        id="pol_x",
        sku="SKU-X",
        qty_ordered=ordered,
        qty_received=int(received_frac * ordered),
        unit_cost=Decimal(cost_cents) / Decimal(100),
    ),
    ordered=st.integers(min_value=1, max_value=1000),
    received_frac=st.floats(min_value=0.0, max_value=1.0),
    cost_cents=st.integers(min_value=0, max_value=1_000_00),
)


@given(
    lines=st.lists(_line, min_size=1, max_size=6),
    amount_cents=st.integers(min_value=1, max_value=2_000_000_00),
)
def test_match_passes_iff_fully_received_and_within_value(lines, amount_cents):
    po = SimpleNamespace(id="po_x", lines=lines)
    amount = Decimal(amount_cents) / Decimal(100)

    result = evaluate_match(po, amount)
    passed = match_blocker(result) is None

    fully_received = all(l.qty_received == l.qty_ordered for l in lines)
    within_value = amount <= result.received_value
    expected_pass = fully_received and within_value

    assert passed == expected_pass


@given(
    lines=st.lists(_line, min_size=1, max_size=6),
    amount_cents=st.integers(min_value=1, max_value=2_000_000_00),
)
def test_received_value_never_uses_float(lines, amount_cents):
    po = SimpleNamespace(id="po_x", lines=lines)
    result = evaluate_match(po, Decimal(amount_cents) / Decimal(100))
    # received_value is an exact 2dp Decimal and equals the hand-computed sum.
    expected = sum((l.unit_cost * l.qty_received for l in lines), Decimal("0"))
    assert result.received_value == expected.quantize(Decimal("0.01"))
