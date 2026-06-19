"""
The 3-way match rule, isolated and pure so it can be unit/property-tested without a database.

"3-way match" compares three documents — the purchase order (what we agreed to buy), the goods
receipt (what actually arrived), and the invoice (what the vendor is billing) — before we agree
to pay. Here the comparison reduces to:

    received_value = Σ(line.unit_cost × line.qty_received)   # value of goods actually received

A match passes only when BOTH hold:
  1. the PO is fully received (decision 1.2: block while anything is still outstanding), and
  2. invoice.amount ≤ received_value (decision 1.3: strict — no tolerance band).

The PO is the source of price truth: received_value uses the PO's unit_cost, never a price the
invoice asserts. The invoice only claims a single total `amount`.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Optional

from app.domain.money import quantize_money

# Blocker reasons map 1:1 onto error codes, so the service can translate them directly.
PARTIAL = "PARTIAL_RECEIPT_PENDING"
EXCEEDS = "MATCH_AMOUNT_EXCEEDS_RECEIVED"


@dataclass(frozen=True)
class MatchResult:
    received_value: Decimal
    invoice_amount: Decimal
    # variance = received_value − invoice_amount. Positive means the invoice is under the
    # received value (under-billed), which is allowed; negative means it exceeds it.
    variance: Decimal
    fully_received: bool
    outstanding: list[dict[str, Any]]


def received_value_of(po: Any) -> Decimal:
    """Value of goods actually received against the PO, at the PO's own unit costs."""
    total = sum((line.unit_cost * line.qty_received for line in po.lines), Decimal("0"))
    return quantize_money(total)


def outstanding_lines(po: Any) -> list[dict[str, Any]]:
    """Lines that still have goods to receive, for the recovery hint payload."""
    result = []
    for line in po.lines:
        remaining = line.qty_ordered - line.qty_received
        if remaining > 0:
            result.append({"line_id": line.id, "sku": line.sku, "outstanding": remaining})
    return result


def evaluate_match(po: Any, invoice_amount: Decimal) -> MatchResult:
    """Compute the comparison facts. Decisions about pass/fail live in `match_blocker`."""
    received = received_value_of(po)
    outstanding = outstanding_lines(po)
    return MatchResult(
        received_value=received,
        invoice_amount=quantize_money(invoice_amount),
        variance=quantize_money(received - invoice_amount),
        fully_received=(len(outstanding) == 0),
        outstanding=outstanding,
    )


def match_blocker(result: MatchResult) -> Optional[str]:
    """
    Return the reason a match cannot pass, or None if it passes.

    Order matters: an incompletely received PO is the blocking condition (and is retriable
    once goods arrive), so we report it before the strict over-value check.
    """
    if not result.fully_received:
        return PARTIAL
    if result.invoice_amount > result.received_value:
        return EXCEEDS
    return None
