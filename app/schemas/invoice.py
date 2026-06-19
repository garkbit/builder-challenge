"""Typed request contract and response serializers for the invoice endpoints."""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field, field_validator

from app.domain.models import Invoice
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
    }


def serialize_match(result: MatchResult) -> dict[str, Any]:
    """The facts an agent needs to reason about a match outcome."""
    return {
        "received_value": result.received_value,
        "invoice_amount": result.invoice_amount,
        "variance": result.variance,
        "fully_received": result.fully_received,
    }
