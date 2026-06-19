"""
Typed request contracts and response serializers for the purchase-order endpoints.

Request DTOs validate at the boundary (no untyped dicts get past here). Serializers turn ORM
objects into plain dicts with money kept as `Decimal` (rendered to 2dp strings on the wire by
AppJSONResponse) and per-line receipt status spelled out for the agent.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field, field_validator

from app.domain.models import GoodsReceipt, POLineItem, PurchaseOrder
from app.domain.money import quantize_money
from app.schemas.common import MoneyField


# --- request models ---------------------------------------------------------------------

class CreatePOLineRequest(BaseModel):
    sku: str = Field(min_length=1, max_length=64)
    description: str = Field(min_length=1, max_length=255)
    qty_ordered: int = Field(ge=1)
    unit_cost: MoneyField

    @field_validator("unit_cost")
    @classmethod
    def _non_negative(cls, value: Decimal) -> Decimal:
        if value < 0:
            raise ValueError("unit_cost must be >= 0")
        return value


class CreatePORequest(BaseModel):
    vendor_id: str = Field(min_length=1)
    lines: list[CreatePOLineRequest] = Field(min_length=1)


class ReceiveLineRequest(BaseModel):
    line_id: str = Field(min_length=1)
    qty_received: int = Field(ge=1)


class ReceiveRequest(BaseModel):
    received_by: str = Field(min_length=1, max_length=128)
    lines: list[ReceiveLineRequest] = Field(min_length=1)


# --- response serializers ---------------------------------------------------------------

def serialize_line(line: POLineItem) -> dict[str, Any]:
    return {
        "id": line.id,
        "sku": line.sku,
        "description": line.description,
        "qty_ordered": line.qty_ordered,
        "qty_received": line.qty_received,
        "qty_outstanding": line.qty_ordered - line.qty_received,
        "unit_cost": line.unit_cost,
        "line_ordered_value": quantize_money(line.unit_cost * line.qty_ordered),
        "line_received_value": quantize_money(line.unit_cost * line.qty_received),
        "fully_received": line.qty_received == line.qty_ordered,
    }


def serialize_po(po: PurchaseOrder) -> dict[str, Any]:
    ordered_total = quantize_money(
        sum((line.unit_cost * line.qty_ordered for line in po.lines), Decimal("0"))
    )
    received_total = quantize_money(
        sum((line.unit_cost * line.qty_received for line in po.lines), Decimal("0"))
    )
    return {
        "id": po.id,
        "vendor_id": po.vendor_id,
        "vendor_name": po.vendor.name if po.vendor else None,
        "status": po.status,
        "created_at": po.created_at,
        "lines": [serialize_line(line) for line in po.lines],
        "totals": {
            "ordered_value": ordered_total,
            "received_value": received_total,
        },
    }


def serialize_receipt(receipt: GoodsReceipt) -> dict[str, Any]:
    return {
        "id": receipt.id,
        "po_id": receipt.po_id,
        "received_by": receipt.received_by,
        "received_at": receipt.received_at,
        "lines": [
            {"po_line_id": line.po_line_id, "qty_received": line.qty_received}
            for line in receipt.lines
        ],
    }
