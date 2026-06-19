"""Sane upper bounds for quantities and money amounts.

Without an upper bound, a hostile or buggy caller can send an astronomically large quantity
or amount that (a) crashes the decimal/SQLite layer (an unhandled 500) and (b) produces an
unbounded line value that feeds the 3-way match later. We cap both at generous-but-finite
limits so oversized input is rejected cleanly with its specific ``INVALID_*`` code (422).
"""
from __future__ import annotations

from decimal import Decimal

# One trillion. Far above any realistic PO/invoice value, far below the decimal context's
# overflow point — so a value at/below this can always be rendered at 2 dp without crashing.
MAX_AMOUNT = Decimal("1000000000000")

# One billion units — generous for a building-materials order, well within SQLite's INTEGER.
MAX_QTY = 1_000_000_000
