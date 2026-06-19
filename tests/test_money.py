"""Unit + property tests for money parsing. Money correctness is non-negotiable."""
from __future__ import annotations

from decimal import Decimal

import pytest
from hypothesis import given, strategies as st

from app.domain.money import MoneyError, format_money, quantize_money, to_money


def test_parses_plain_string():
    assert to_money("12.50") == Decimal("12.50")


def test_parses_integer():
    assert to_money(7) == Decimal("7.00")


def test_rejects_three_decimal_places():
    with pytest.raises(MoneyError):
        to_money("12.999")


def test_trailing_zeros_are_equivalent_not_rejected():
    # "12.100" is numerically 12.10, so it is accepted and normalised.
    assert to_money("12.100") == Decimal("12.10")


def test_rejects_nan_and_infinity():
    with pytest.raises(MoneyError):
        to_money("NaN")
    with pytest.raises(MoneyError):
        to_money("Infinity")


def test_rejects_bool():
    with pytest.raises(MoneyError):
        to_money(True)


def test_rejects_garbage_string():
    with pytest.raises(MoneyError):
        to_money("twelve dollars")


def test_float_with_excess_precision_is_rejected():
    # 0.1 + 0.2 == 0.30000000000000004 as a float; we reject it rather than silently round.
    with pytest.raises(MoneyError):
        to_money(0.1 + 0.2)


def test_format_always_two_dp():
    assert format_money(Decimal("5")) == "5.00"
    assert format_money(Decimal("5.1")) == "5.10"
    assert format_money(Decimal("5.10")) == "5.10"


def test_quantize_uses_banker_rounding():
    # ROUND_HALF_EVEN: 2.005 -> 2.00 (rounds to the even neighbour), 2.015 -> 2.02.
    assert quantize_money(Decimal("2.005")) == Decimal("2.00")
    assert quantize_money(Decimal("2.015")) == Decimal("2.02")


@given(
    dollars=st.integers(min_value=0, max_value=10**9),
    cents=st.integers(min_value=0, max_value=99),
)
def test_money_roundtrip_preserves_cents(dollars, cents):
    text = f"{dollars}.{cents:02d}"
    parsed = to_money(text)
    # No cent is ever lost or invented on the way in and back out.
    assert format_money(parsed) == text
