"""Response serializer for vendors."""
from __future__ import annotations

from typing import Any

from app.domain.models import Vendor


def serialize_vendor(vendor: Vendor) -> dict[str, Any]:
    return {
        "id": vendor.id,
        "name": vendor.name,
        "payment_terms": vendor.payment_terms,
        "category": vendor.category,
        "is_active": vendor.is_active,
        "credit_limit": vendor.credit_limit,  # Decimal or None
    }
