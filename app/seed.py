"""Deterministic startup seed (REQUIREMENTS.md C4).

Every fresh boot produces the same vendors, chart of accounts, and SKUs with the same stable
ids/codes, so demos and tests can reference them literally (e.g. vendor ``v-acme``, account
``2000``, ``SKU-1001``). The seed deliberately covers active/inactive vendors and both
categories so every GL/expense branch is reachable end to end.
"""
from __future__ import annotations

from decimal import Decimal

from sqlalchemy.orm import Session

from app.domain.enums import AccountType, VendorCategory
from app.domain.models import Account, Sku, Vendor

VENDORS = [
    # id, name, payment_terms, category, is_active, credit_limit
    ("v-acme", "ACME Building Supply", "NET30", VendorCategory.MATERIALS, True, "100000.00"),
    ("v-global", "Global Lumber Co", "NET60", VendorCategory.MATERIALS, True, "50000.00"),
    ("v-bright", "Brightline Electrical", "NET30", VendorCategory.SERVICES, True, "20000.00"),
    ("v-defunct", "Defunct Drywall", "NET30", VendorCategory.SERVICES, False, "10000.00"),
]

ACCOUNTS = [
    # code, name, type
    ("2000", "AP Control", AccountType.LIABILITY),
    ("5000", "Cost of Materials", AccountType.EXPENSE),
    ("5100", "Outside Services", AccountType.EXPENSE),
]

# Which expense account a vendor category posts to (used by GL posting, C12).
CATEGORY_TO_EXPENSE_ACCOUNT = {
    VendorCategory.MATERIALS: "5000",
    VendorCategory.SERVICES: "5100",
}

AP_CONTROL_ACCOUNT = "2000"

SKUS = [
    # sku, description, default_unit_cost
    ("SKU-1001", "Portland Cement 50kg bag", "10.00"),
    ("SKU-1002", "Rebar #4 20ft", "25.00"),
    ("SKU-1003", "Plywood sheet 4x8 3/4in", "38.50"),
    ("SKU-1004", "Drywall 4x8 1/2in", "14.25"),
    ("SKU-1005", "2x4 Lumber 8ft", "4.75"),
    ("SKU-2001", "Roofing shingles bundle", "32.00"),
    ("SKU-9234", "Copper Wire 12AWG 100ft", "89.99"),
]


def seed(db: Session) -> None:
    """Insert the seed data. Idempotent for a fresh database (each app boots a clean one)."""
    if db.query(Vendor).count() > 0:
        return  # already seeded (defensive; normally the DB is brand new)

    for vid, name, terms, category, active, limit in VENDORS:
        db.add(
            Vendor(
                id=vid,
                name=name,
                payment_terms=terms,
                category=category,
                is_active=active,
                credit_limit=Decimal(limit),
                credit_hold=False,
            )
        )
    for code, name, acct_type in ACCOUNTS:
        db.add(Account(code=code, name=name, type=acct_type))
    for sku, desc, cost in SKUS:
        db.add(Sku(sku=sku, description=desc, default_unit_cost=Decimal(cost)))
    db.commit()
