"""
Money handling — the single place where we turn external input into safe money values.

Why this module exists: money must never be a binary `float` (floats can't represent
amounts like 0.10 exactly, so they drift by fractions of a cent). We use Python's
`Decimal` everywhere and always render to exactly two decimal places. Every amount that
enters the system from an agent/HTTP caller goes through `to_money()` first.
"""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_EVEN, InvalidOperation
from typing import Union

# A money value always has exactly two decimal places, e.g. "12.50".
TWO_PLACES = Decimal("0.01")

# The types we accept from the boundary. We deliberately also accept `float` but only so
# we can reject it cleanly if it carries more than 2 decimal places (see below).
Number = Union[Decimal, int, str, float]


class MoneyError(ValueError):
    """Raised when a value cannot be interpreted as valid 2-decimal-place money."""


def to_money(value: Number) -> Decimal:
    """
    Parse an external value into a `Decimal` with at most two decimal places.

    Rules (enforced here so callers never have to):
    - Strings and ints are parsed exactly ("12.50" -> Decimal("12.50")).
    - Floats are read via their text form (12.5 -> "12.5") so we honour what a human
      meant, not the raw binary expansion — but anything with more than 2 dp is rejected.
    - NaN / Infinity are rejected.
    - More than 2 decimal places is rejected (e.g. "12.999") rather than silently rounded,
      so an agent gets a clear error instead of a surprise truncation.
    """
    # `bool` is a subclass of `int` in Python, so guard it explicitly — True/False is not money.
    if isinstance(value, bool):
        raise MoneyError("Boolean is not a valid money value.")

    if isinstance(value, Decimal):
        parsed = value
    elif isinstance(value, int):
        parsed = Decimal(value)
    elif isinstance(value, str):
        try:
            parsed = Decimal(value.strip())
        except InvalidOperation:
            raise MoneyError(f"'{value}' is not a valid number.")
    elif isinstance(value, float):
        # str(12.5) == "12.5" (clean), not "12.5000000001". We still reject >2dp below.
        parsed = Decimal(str(value))
    else:
        raise MoneyError(f"Unsupported money type: {type(value).__name__}")

    # `is_finite()` is False for NaN and Infinity — both are nonsense as an amount.
    if not parsed.is_finite():
        raise MoneyError("Money must be a finite number (no NaN/Infinity).")

    # If rounding to 2dp would change the value, the input had more precision than allowed.
    # Decimal compares numerically, so "12.100" (== 12.10) is fine but "12.999" is not.
    if parsed != parsed.quantize(TWO_PLACES, rounding=ROUND_HALF_EVEN):
        raise MoneyError("Money must have at most 2 decimal places.")

    return quantize_money(parsed)


def quantize_money(value: Decimal) -> Decimal:
    """Snap a Decimal to exactly 2 decimal places using banker's rounding (ROUND_HALF_EVEN)."""
    return value.quantize(TWO_PLACES, rounding=ROUND_HALF_EVEN)


def format_money(value: Decimal) -> str:
    """Render money for the wire as a fixed 2dp string, e.g. Decimal('5') -> '5.00'."""
    return f"{quantize_money(value):.2f}"
