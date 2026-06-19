"""Money handling (REQUIREMENTS.md C2).

The one rule that matters: **money is always a ``Decimal``, never a ``float``** — and it is
rendered to exactly two decimal places as a *string*.

Why this is strict (for a reader new to the domain): floating-point numbers can't represent
most decimal fractions exactly. ``0.1 + 0.2`` is ``0.30000000000000004`` as a float, and
``round(2.675, 2)`` gives ``2.67`` (not ``2.68``) because ``2.675`` is really ``2.67499…``
in binary. For money that is unacceptable. So we parse money only from strings/ints/Decimals
(never floats), compute with ``Decimal``, and round with an explicit, consistent rule.

This module is the *money boundary*: every value that enters as money goes through
``to_decimal``, which rejects anything that isn't a finite, plain-decimal number — including
the sneaky ones ``Decimal`` would otherwise accept (``"NaN"``, ``"Infinity"``, scientific
notation, underscores, whitespace). That keeps poison values like ``"NaN"`` from ever
reaching the wire as a financial amount.
"""
from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

# Two decimal places — the precision of a cent.
_CENTS = Decimal("0.01")

# Strict wire form for a money string: optional leading minus, ASCII digits, optional
# fractional part. No whitespace, no '+', no underscores, no exponent ('e'), no 'NaN'/'Inf'.
# We use [0-9] (not \d) on purpose: in a `str` pattern \d also matches non-ASCII numerals
# (Arabic-Indic, fullwidth, etc.), which Decimal() would then accept — letting a spoofed /
# mixed-script "amount" become real money. [0-9] keeps this a strict ASCII gate.
_MONEY_STR_RE = re.compile(r"-?[0-9]+(\.[0-9]+)?")


class MoneyError(ValueError):
    """Raised when a value can't be interpreted as money. The API boundary (Step 4+) catches
    this and turns it into a machine-readable ``INVALID_*`` error code (a clean 422), rather
    than letting a raw ``decimal`` exception become an unhandled 500."""


def to_decimal(value: str | int | Decimal) -> Decimal:
    """Parse a money value into a *finite* ``Decimal``.

    Accepts ``str`` (strict plain-decimal form, e.g. ``"12.50"``), ``int``, or a finite
    ``Decimal``. Rejects ``float`` (precision), ``bool``, non-finite values (``NaN``/``Inf``),
    and malformed strings (whitespace, ``+``, underscores, scientific notation, empty).
    """
    if isinstance(value, bool):  # bool is an int subclass; reject it explicitly
        raise MoneyError("money must not be a boolean")
    if isinstance(value, Decimal):
        if not value.is_finite():  # blocks Decimal('NaN'), Decimal('sNaN'), Decimal('Infinity')
            raise MoneyError(f"money must be a finite number, got {value!r}")
        return value
    if isinstance(value, int):
        return Decimal(value)  # ints are always finite
    if isinstance(value, str):
        # fullmatch rejects "NaN"/"inf"/"1e9"/" 12.50 "/"+12.50"/"1_000"/""/"12."/".5".
        if not _MONEY_STR_RE.fullmatch(value):
            raise MoneyError(f"not a valid money string: {value!r}")
        try:
            return Decimal(value)
        except InvalidOperation as exc:  # pragma: no cover - regex already excludes this
            raise MoneyError(f"not a valid money string: {value!r}") from exc
    if isinstance(value, float):
        raise MoneyError("money must not be a float (use a string or Decimal)")
    raise MoneyError(f"unsupported money type: {type(value).__name__}")


def has_max_2dp(value: Decimal) -> bool:
    """True if ``value`` has at most two *significant* decimal places (``12.5``, ``12.50`` and
    even ``12.5000`` are OK because they equal 12.50; ``12.005`` is not). Assumes a finite
    Decimal (use ``to_decimal`` first); a non-finite value returns ``False`` defensively.

    We ``normalize()`` first so trailing zeros don't cause a false rejection of a value that
    is genuinely 2 dp — e.g. ``Decimal("10.5000")`` normalizes to ``10.5`` (exponent -1)."""
    if not value.is_finite():
        return False
    # normalize() strips trailing zeros to the canonical form; exponent is then the power of
    # ten of the least-significant *significant* digit. "At most 2 dp" => exponent >= -2.
    exponent = value.normalize().as_tuple().exponent
    return isinstance(exponent, int) and exponent >= -2


def is_positive(value: Decimal) -> bool:
    """True if ``value`` is strictly greater than zero. Precondition: ``value`` is finite
    (guaranteed when it came through ``to_decimal``)."""
    return value.is_finite() and value > 0


def is_valid_amount(value: Decimal) -> bool:
    """True if ``value`` is a valid money amount to accept at the boundary: finite, strictly
    positive, at most 2 decimal places, and not absurdly large. Used by services to decide
    between accepting a value and raising ``INVALID_UNIT_COST`` / ``INVALID_AMOUNT``.

    The magnitude cap (``MAX_AMOUNT``) matters: without it, an oversized value would later
    crash ``quantize_money`` (a 500) instead of being rejected cleanly here (a 422). Note the
    value is validated *by value* — a numerically-valid amount written in scientific notation
    (e.g. JSON ``1e3`` = 1000) is accepted exactly; only the strict *string* parser
    (``to_decimal``) additionally forbids the scientific-notation string form."""
    from app.domain.limits import MAX_AMOUNT  # local import avoids any import-order coupling

    return value.is_finite() and value > 0 and value <= MAX_AMOUNT and has_max_2dp(value)


def quantize_money(value: Decimal) -> Decimal:
    """Round a finite ``Decimal`` to 2 dp using ROUND_HALF_UP (ties round away from zero), and
    normalize a rounded-to-zero result so we never emit negative zero (``-0.00``).

    Raises ``MoneyError`` if the value is too large to represent at 2 dp within the decimal
    context (rather than leaking a raw ``InvalidOperation`` / 500)."""
    if not value.is_finite():
        raise MoneyError(f"cannot render a non-finite money value: {value!r}")
    try:
        rounded = value.quantize(_CENTS, rounding=ROUND_HALF_UP)
    except InvalidOperation as exc:
        raise MoneyError(f"money value too large to represent at 2dp: {value}") from exc
    if rounded == 0:
        return rounded.copy_abs()  # turn a possible Decimal('-0.00') into Decimal('0.00')
    return rounded


def render_money(value: str | int | Decimal) -> str:
    """Render money as a fixed 2-dp string (e.g. ``Decimal('1250') -> "1250.00"``). This is
    the only form money takes on the wire; it never goes out as a bare JSON number. The result
    always matches ``^-?\\d+\\.\\d{2}$``."""
    return str(quantize_money(to_decimal(value)))
