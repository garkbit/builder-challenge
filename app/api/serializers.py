"""Convert ORM objects into JSON-native dicts for the response envelope.

Centralizing serialization here (rather than inline in routers) keeps the transport layer
thin and guarantees one critical rule in one place: **money is always rendered to a 2-dp
string** via ``render_money`` — a raw ``Decimal`` never reaches the JSON encoder.
"""
from __future__ import annotations

from app.domain.money import render_money


def vendor_to_dict(v) -> dict:
    return {
        "id": v.id,
        "name": v.name,
        "payment_terms": v.payment_terms,
        "category": v.category.value,
        "is_active": v.is_active,
        # credit_limit / credit_hold are Stretch (S2) fields, but always present for a stable
        # shape; credit_limit is rendered as money when set.
        "credit_limit": render_money(v.credit_limit) if v.credit_limit is not None else None,
        "credit_hold": v.credit_hold,
    }


def sku_to_dict(s) -> dict:
    return {
        "sku": s.sku,
        "description": s.description,
        "default_unit_cost": render_money(s.default_unit_cost),
    }
