"""Typed request contracts (Pydantic) for the API boundary.

These pin the *structure* of a request (field names, types, no unknown fields). Business rules
that need a specific machine code — quantity > 0, money positive and 2-dp, vendor active, etc.
— are enforced in the service layer so they return the right ``INVALID_*`` code rather than a
generic ``VALIDATION_ERROR``.

``unit_cost``/``amount`` are typed ``Decimal``; combined with the ``parse_float=Decimal`` body
parsing (see app/api/parsing.py), money values arrive exact from the wire.
"""
from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class POLineItemIn(BaseModel):
    model_config = ConfigDict(extra="forbid")  # reject unknown fields (strict agent contract)

    sku: str
    description: str | None = None
    qty_ordered: int
    unit_cost: Decimal

    @field_validator("qty_ordered", "unit_cost", mode="before")
    @classmethod
    def _reject_bool(cls, v):
        # JSON true/false would otherwise coerce to 1/0 (qty) or Decimal(1)/(0) (cost) — a
        # boolean must never silently become a quantity or an amount.
        if isinstance(v, bool):
            raise ValueError("must not be a boolean")
        return v


class POCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vendor_id: str
    line_items: list[POLineItemIn]


class ReceiptLineIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # A receipt line identifies its PO line either by po_line_id (canonical) or by sku
    # (allowed only when the SKU is unique on the PO). At least one must be present.
    po_line_id: str | None = None
    sku: str | None = None
    qty_received: int

    @field_validator("qty_received", mode="before")
    @classmethod
    def _reject_bool(cls, v):
        if isinstance(v, bool):
            raise ValueError("must not be a boolean")
        return v

    @model_validator(mode="after")
    def _require_line_key(self):
        if not self.po_line_id and not self.sku:
            raise ValueError("each receipt line needs a po_line_id or a sku")
        return self


class ReceiveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    received_by: str
    line_items: list[ReceiptLineIn] = Field(min_length=1)


class InvoiceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vendor_id: str
    po_id: str
    # Bounded and trimmed: a blank or whitespace-padded invoice number must not slip past the
    # duplicate-payment guard (e.g. " INV-1 " must be treated as "INV-1").
    invoice_number: str = Field(min_length=1, max_length=100)
    amount: Decimal

    @field_validator("invoice_number", mode="before")
    @classmethod
    def _strip_number(cls, v):
        return v.strip() if isinstance(v, str) else v

    @field_validator("amount", mode="before")
    @classmethod
    def _reject_bool(cls, v):
        if isinstance(v, bool):
            raise ValueError("must not be a boolean")
        return v
