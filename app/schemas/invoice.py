"""Typed request contract and response serializers for the invoice endpoints."""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field, field_validator

from app.domain.accounts import account_name
from app.domain.models import GLEntry, Invoice
from app.domain.money import quantize_money
from app.schemas.common import MoneyField
from app.services.matching import MatchResult


class CreateInvoiceRequest(BaseModel):
    vendor_id: str = Field(min_length=1)
    po_id: str = Field(min_length=1)
    invoice_number: str = Field(min_length=1, max_length=64)
    amount: MoneyField

    @field_validator("amount")
    @classmethod
    def _positive(cls, value: Decimal) -> Decimal:
        if value <= 0:
            raise ValueError("amount must be > 0")
        return value


def serialize_invoice(invoice: Invoice) -> dict[str, Any]:
    return {
        "id": invoice.id,
        "vendor_id": invoice.vendor_id,
        "po_id": invoice.po_id,
        "invoice_number": invoice.invoice_number,
        "amount": invoice.amount,
        "status": invoice.status,
        "created_at": invoice.created_at,
        # Empty until the invoice is approved; lets GET /invoices/{id} show the posting.
        "gl_entries": [serialize_gl_entry(entry) for entry in invoice.gl_entries],
    }


def serialize_gl_entry(entry: GLEntry) -> dict[str, Any]:
    return {
        "id": entry.id,
        "account_code": entry.account_code,
        "account_name": account_name(entry.account_code),
        "debit": entry.debit,
        "credit": entry.credit,
        "posted_at": entry.posted_at,
    }


def serialize_gl_posting(entries: list[GLEntry]) -> dict[str, Any]:
    """The GL posting plus its totals, so an agent can confirm the books balanced."""
    total_debit = quantize_money(sum((entry.debit for entry in entries), Decimal("0")))
    total_credit = quantize_money(sum((entry.credit for entry in entries), Decimal("0")))
    return {
        "entries": [serialize_gl_entry(entry) for entry in entries],
        "total_debit": total_debit,
        "total_credit": total_credit,
        "balanced": total_debit == total_credit,
    }


def serialize_match(result: MatchResult) -> dict[str, Any]:
    """The facts an agent needs to reason about a match outcome."""
    return {
        "received_value": result.received_value,
        "invoice_amount": result.invoice_amount,
        "variance": result.variance,
        "fully_received": result.fully_received,
    }
