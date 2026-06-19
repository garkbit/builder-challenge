"""Step 6 (C3): the canonical body-hash contract that idempotency correctness depends on."""
from __future__ import annotations

from decimal import Decimal

from app.domain.idempotency import canonical_body_hash


def _h(d):
    return canonical_body_hash(d)


def test_numeric_formatting_does_not_change_hash():
    # 12.5 == 12.50, and 100 (int) == 100.0 (Decimal) — a reformatted retry must still match.
    assert _h({"a": Decimal("12.5")}) == _h({"a": Decimal("12.50")})
    assert _h({"a": 100}) == _h({"a": Decimal("100.0")})
    assert _h({"a": Decimal("100.00")}) == _h({"a": 100})


def test_key_order_does_not_change_hash():
    assert _h({"a": 1, "b": 2}) == _h({"b": 2, "a": 1})


def test_int_and_string_do_not_collide():
    # A number and its string form are genuinely different bodies (no type-confusion replay).
    assert _h({"a": 10}) != _h({"a": "10"})


def test_genuinely_different_bodies_differ():
    assert _h({"qty": 30}) != _h({"qty": 31})
    assert _h({"received_by": "a", "qty": 1}) != _h({"received_by": "b", "qty": 1})


def test_bool_is_not_treated_as_number():
    # True must not normalize to the same fingerprint as 1.
    assert _h({"a": True}) != _h({"a": 1})
