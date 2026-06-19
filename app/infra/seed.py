"""
Startup seed data so the API is immediately callable.

Three vendors, including one deliberately inactive (Cement Co) so the "inactive vendor cannot
order" rule can be demonstrated against a real id straight away. Vendor ids are stable and
readable (e.g. `ven_acme`) so README/curl examples don't change between runs. Reference SKUs
live in `app.domain.catalog` and are exposed via `GET /skus`.
"""
from __future__ import annotations

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.enums import PaymentTerms, VendorCategory
from app.domain.models import Vendor

SEED_VENDORS = [
    {
        "id": "ven_acme",
        "name": "ACME Building Supply",
        "payment_terms": PaymentTerms.NET30,
        "category": VendorCategory.MATERIALS,
        "is_active": True,
        "credit_limit": Decimal("50000.00"),
    },
    {
        "id": "ven_northwind",
        "name": "Northwind Lumber",
        "payment_terms": PaymentTerms.NET60,
        "category": VendorCategory.LUMBER,
        "is_active": True,
        "credit_limit": Decimal("100000.00"),
    },
    {
        "id": "ven_cement",
        "name": "Cement Co",
        "payment_terms": PaymentTerms.NET30,
        "category": VendorCategory.MATERIALS,
        "is_active": False,  # inactive on purpose: demonstrates the VENDOR_INACTIVE rule
        "credit_limit": Decimal("20000.00"),
    },
]


def seed_if_empty(session: Session) -> None:
    """Insert demo vendors if none exist yet. Safe to call on every startup."""
    already_seeded = session.scalar(select(Vendor).limit(1))
    if already_seeded is not None:
        return
    for vendor_fields in SEED_VENDORS:
        session.add(Vendor(**vendor_fields))
