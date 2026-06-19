"""Step 2 (C2): money is exact Decimal, rounded HALF_UP, rendered to 2-dp strings."""
from __future__ import annotations

import re
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

_MONEY_WIRE = re.compile(r"-?\d+\.\d{2}")  # the C2 contract shape

from app.domain.limits import MAX_AMOUNT
from app.domain.money import (
    MoneyError,
    has_max_2dp,
    is_positive,
    is_valid_amount,
    render_money,
    to_decimal,
)


def test_render_rounds_half_up_not_half_even():
    # The headline: ties round AWAY from zero (HALF_UP), not to-even (Python's default).
    assert render_money("0.125") == "0.13"  # HALF_EVEN would give "0.12"
    assert render_money("2.675") == "2.68"  # the classic float trap (float gives 2.67)
    assert render_money("0.135") == "0.14"


def test_render_negative_and_no_negative_zero():
    assert render_money("-0.005") == "-0.01"  # ties away from zero
    assert render_money("-0.001") == "0.00"   # rounds to zero -> never "-0.00"
    assert render_money("-1250.5") == "-1250.50"


def test_render_pads_to_two_dp():
    assert render_money("1250") == "1250.00"
    assert render_money(Decimal("37.5")) == "37.50"
    assert render_money(1250) == "1250.00"


def test_no_float_drift():
    # The reason we use Decimal: 0.1 + 0.2 must be exactly 0.30, not 0.30000000000000004.
    assert to_decimal("0.1") + to_decimal("0.2") == Decimal("0.3")
    assert render_money(to_decimal("0.1") + to_decimal("0.2")) == "0.30"


def test_floats_are_rejected():
    # Accepting a float would silently reintroduce precision bugs.
    with pytest.raises(MoneyError):
        to_decimal(2.675)
    with pytest.raises(MoneyError):
        to_decimal(True)  # bool is an int subclass; reject explicitly
    with pytest.raises(MoneyError):
        to_decimal("not-a-number")


@pytest.mark.parametrize(
    "bad",
    [
        "NaN", "nan", "sNaN", "Infinity", "inf", "-inf", "Inf",  # non-finite via string
        Decimal("NaN"), Decimal("sNaN"), Decimal("Infinity"), Decimal("-Infinity"),  # via Decimal
        "1e9", "1E9", "1.5e3",  # scientific notation is not valid wire money
        " 12.50 ", "+12.50", "1_000", "", "12.", ".5", "12.5.0", "abc",  # malformed strings
        "١٢.٥٠", "12.５０", "৩.১৪",  # non-ASCII numerals must not be accepted as money
    ],
)
def test_to_decimal_rejects_nonfinite_and_malformed(bad):
    # The dangerous cases: none of these may ever become a money value. They must raise
    # MoneyError (a clean 422 at the boundary), never slip through or raise a raw decimal error.
    with pytest.raises(MoneyError):
        to_decimal(bad)


def test_render_never_emits_nan_or_infinity():
    # Belt-and-suspenders: even if a non-finite Decimal reaches the renderer, it raises
    # MoneyError rather than emitting the string "NaN"/"Infinity" onto the wire.
    for bad in (Decimal("NaN"), Decimal("Infinity"), Decimal("-Infinity")):
        with pytest.raises(MoneyError):
            render_money(bad)


def test_oversized_value_raises_clean_error_not_crash():
    # A value too large to quantize at 2dp must raise MoneyError, not a raw InvalidOperation
    # (which would surface as a 500 instead of a controlled rejection).
    with pytest.raises(MoneyError):
        render_money("9" * 40)
    with pytest.raises(MoneyError):
        render_money(Decimal("1E30"))


def test_has_max_2dp():
    assert has_max_2dp(Decimal("12"))
    assert has_max_2dp(Decimal("12.5"))
    assert has_max_2dp(Decimal("12.50"))
    assert has_max_2dp(Decimal("10.5000"))  # trailing zeros: still 2dp (== 10.50)
    assert has_max_2dp(Decimal("100.00"))
    assert not has_max_2dp(Decimal("12.005"))
    assert not has_max_2dp(Decimal("0.001"))


def test_is_positive():
    assert is_positive(Decimal("0.01"))
    assert not is_positive(Decimal("0"))
    assert not is_positive(Decimal("-0.01"))


def test_is_valid_amount():
    assert is_valid_amount(Decimal("0.01"))
    assert is_valid_amount(Decimal("1000000.00"))
    assert is_valid_amount(MAX_AMOUNT)  # boundary: at the cap is OK
    assert not is_valid_amount(MAX_AMOUNT + 1)  # over the cap -> rejected (no 500 downstream)
    assert not is_valid_amount(Decimal("0"))
    assert not is_valid_amount(Decimal("-5.00"))
    assert not is_valid_amount(Decimal("1.005"))  # >2dp
    assert not is_valid_amount(Decimal("NaN"))
    assert not is_valid_amount(Decimal("Infinity"))


@given(
    st.integers(min_value=-10_000_000, max_value=10_000_000),
    st.integers(min_value=0, max_value=99),
)
def test_render_always_matches_wire_contract(whole, cents):
    # Property: any in-range decimal renders to a string matching the C2 contract exactly.
    value = Decimal(whole) + (Decimal(cents) / Decimal(100)) * (1 if whole >= 0 else -1)
    rendered = render_money(value)
    assert _MONEY_WIRE.fullmatch(rendered), rendered
    assert rendered != "-0.00"  # never negative zero
