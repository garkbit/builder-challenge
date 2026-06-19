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

from pydantic import BaseModel, ConfigDict, field_validator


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
