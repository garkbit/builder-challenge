"""
Reference SKU catalogue (building-materials items).

SKUs are not a first-class table in this build — a purchase-order line just carries a `sku`
string and its own `unit_cost`. This static catalogue exists so callers (and the agent
wrapper) can discover valid SKUs and sensible reference prices via `GET /skus`, and is what
the brief means by "seed 5-10 SKUs on startup so we can call endpoints immediately".
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any

REFERENCE_SKUS: list[dict[str, Any]] = [
    {"sku": "SKU-1001", "description": "2x4x8 Framing Stud", "unit_cost": Decimal("3.75")},
    {"sku": "SKU-1002", "description": '1/2" Drywall Sheet 4x8', "unit_cost": Decimal("12.50")},
    {"sku": "SKU-1003", "description": "80lb Concrete Mix Bag", "unit_cost": Decimal("6.25")},
    {"sku": "SKU-2010", "description": "16d Framing Nails 50lb Box", "unit_cost": Decimal("58.00")},
    {"sku": "SKU-2011", "description": "Construction Screws 5lb Box", "unit_cost": Decimal("24.99")},
    {"sku": "SKU-3000", "description": "R13 Insulation Roll", "unit_cost": Decimal("42.00")},
    {"sku": "SKU-4500", "description": '7/16" OSB Sheathing 4x8', "unit_cost": Decimal("18.75")},
    {"sku": "SKU-9234", "description": "Portland Cement 94lb Bag", "unit_cost": Decimal("12.50")},
]

# Fast lookup by SKU code (used by the agent wrapper to resolve a price when one is omitted).
SKU_INDEX: dict[str, dict[str, Any]] = {item["sku"]: item for item in REFERENCE_SKUS}
