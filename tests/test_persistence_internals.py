"""Step 3 internals: money round-trips exactly, FKs are enforced, and the money-as-TEXT
SQL-ordering hazard is pinned so a future author doesn't trust SQL money comparisons.
"""
from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from app.db import Base, make_engine, make_session_factory
from app.domain import models  # noqa: F401 - registers tables on Base.metadata
from app.domain.enums import InvoiceStatus, VendorCategory
from app.domain.models import Invoice, PurchaseOrder, Sku, Vendor


def _fresh_session():
    engine = make_engine()
    Base.metadata.create_all(engine)
    return make_session_factory(engine)()


@pytest.mark.parametrize("value", ["0.00", "0.10", "12.50", "89.99", "100000.00", "9999999999.99"])
def test_moneytype_roundtrips_exactly(value):
    db = _fresh_session()
    db.add(Sku(sku="X", description="d", default_unit_cost=Decimal(value)))
    db.commit()
    db.expire_all()  # force a reload from the database, not the identity-map cache
    loaded = db.get(Sku, "X")
    assert isinstance(loaded.default_unit_cost, Decimal)
    assert str(loaded.default_unit_cost) == value  # exact, no float drift


def test_foreign_keys_are_enforced():
    # An orphan FK (PO referencing a vendor that does not exist) must be rejected by the DB.
    db = _fresh_session()
    db.add(PurchaseOrder(id="po-x", vendor_id="vendor-does-not-exist"))
    with pytest.raises(IntegrityError):
        db.commit()


def test_invoice_number_unique_per_vendor_backstop():
    # The DB UNIQUE(vendor_id, invoice_number) is the duplicate-payment backstop behind the
    # service's code-level check. Proves the constraint exists and raises IntegrityError.
    db = _fresh_session()
    db.add(Vendor(id="v1", name="x", payment_terms="NET30", category=VendorCategory.MATERIALS, is_active=True))
    db.add(PurchaseOrder(id="po1", vendor_id="v1"))
    db.commit()
    db.add(Invoice(vendor_id="v1", po_id="po1", invoice_number="N1", amount=Decimal("1.00"), status=InvoiceStatus.PENDING))
    db.commit()
    db.add(Invoice(vendor_id="v1", po_id="po1", invoice_number="N1", amount=Decimal("2.00"), status=InvoiceStatus.PENDING))
    with pytest.raises(IntegrityError):
        db.commit()


def test_money_columns_sort_lexicographically_in_sql_HAZARD():
    # This test documents WHY we never compare/sum money in SQL: stored as TEXT, the DB sorts
    # money as strings. "100000.00" comes BEFORE "12.50". If this ever changes (e.g. money
    # becomes integer cents), update the money-comparison strategy accordingly.
    db = _fresh_session()
    db.add_all(
        [
            Sku(sku="A", description="d", default_unit_cost=Decimal("100000.00")),
            Sku(sku="B", description="d", default_unit_cost=Decimal("12.50")),
            Sku(sku="C", description="d", default_unit_cost=Decimal("9.00")),
        ]
    )
    db.commit()
    ordered = db.query(Sku).order_by(Sku.default_unit_cost).all()
    sql_order = [s.sku for s in ordered]
    # Lexicographic: "100000.00" < "12.50" < "9.00"  -> A, B, C  (NOT numeric order C, B, A)
    assert sql_order == ["A", "B", "C"]
    # The correct (numeric) order requires sorting in Python with Decimal:
    numeric_order = [s.sku for s in sorted(ordered, key=lambda s: s.default_unit_cost)]
    assert numeric_order == ["C", "B", "A"]
