"""SQLAlchemy ORM models — the relational shape of the P2P domain (ARCHITECTURE.md).

The brief's six core entities are all here (Vendor, PurchaseOrder, POLineItem, GoodsReceipt,
Invoice, GLEntry) plus a few supporting tables flagged ``[ext]`` in ARCHITECTURE.md (Account,
Sku, GoodsReceiptLineItem). Money columns use ``MoneyType`` (stored as exact-decimal text).

We define the whole schema up front so later build steps don't have to change it.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from app.db import Base, MoneyType
from app.domain.enums import AccountType, InvoiceStatus, POStatus, VendorCategory


def new_id(prefix: str) -> str:
    """A short, unique id with a human-readable prefix (e.g. ``po-3f9a1c2b4d5e``). Prefixes
    make ids self-describing in logs and agent traces."""
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Vendor(Base):
    __tablename__ = "vendors"

    id = Column(String, primary_key=True)
    name = Column(String, nullable=False)
    payment_terms = Column(String, nullable=False)  # "NET30" / "NET60"
    category = Column(SAEnum(VendorCategory), nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)
    # credit_limit / credit_hold drive Stretch S2; seeded now, harmless until then.
    credit_limit = Column(MoneyType, nullable=True)
    credit_hold = Column(Boolean, nullable=False, default=False)


class Account(Base):
    """A chart-of-accounts entry. ``code`` is the GL account number (e.g. "2000")."""

    __tablename__ = "accounts"

    code = Column(String, primary_key=True)
    name = Column(String, nullable=False)
    type = Column(SAEnum(AccountType), nullable=False)


class Sku(Base):
    """A catalog item. Convenience/reference data; ``default_unit_cost`` is informational."""

    __tablename__ = "skus"

    sku = Column(String, primary_key=True)
    description = Column(String, nullable=False)
    default_unit_cost = Column(MoneyType, nullable=False)


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"

    id = Column(String, primary_key=True, default=lambda: new_id("po"))
    vendor_id = Column(String, ForeignKey("vendors.id"), nullable=False)
    status = Column(SAEnum(POStatus), nullable=False, default=POStatus.DRAFT)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)

    vendor = relationship("Vendor")
    # order_by position so PO detail always lists lines in the order they were created
    # (the "line 1 / line 2" the caller submitted), not in random primary-key order.
    line_items = relationship(
        "POLineItem",
        back_populates="purchase_order",
        cascade="all, delete-orphan",
        order_by="POLineItem.position",
    )


class POLineItem(Base):
    __tablename__ = "po_line_items"

    po_line_id = Column(String, primary_key=True, default=lambda: new_id("pol"))
    po_id = Column(String, ForeignKey("purchase_orders.id"), nullable=False)
    position = Column(Integer, nullable=False, default=0)  # 0-based input order, for stable listing
    sku = Column(String, nullable=False)
    description = Column(String, nullable=True)
    qty_ordered = Column(Integer, nullable=False)
    unit_cost = Column(MoneyType, nullable=False)
    # qty_received is maintained as the running sum of this line's goods-receipt lines.
    qty_received = Column(Integer, nullable=False, default=0)

    purchase_order = relationship("PurchaseOrder", back_populates="line_items")


class GoodsReceipt(Base):
    __tablename__ = "goods_receipts"

    id = Column(String, primary_key=True, default=lambda: new_id("gr"))
    po_id = Column(String, ForeignKey("purchase_orders.id"), nullable=False)
    received_by = Column(String, nullable=False)
    received_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)

    line_items = relationship(
        "GoodsReceiptLineItem", back_populates="goods_receipt", cascade="all, delete-orphan"
    )


class GoodsReceiptLineItem(Base):
    __tablename__ = "goods_receipt_line_items"

    id = Column(String, primary_key=True, default=lambda: new_id("grl"))
    goods_receipt_id = Column(String, ForeignKey("goods_receipts.id"), nullable=False)
    po_line_id = Column(String, ForeignKey("po_line_items.po_line_id"), nullable=False)
    qty_received = Column(Integer, nullable=False)

    goods_receipt = relationship("GoodsReceipt", back_populates="line_items")


class Invoice(Base):
    __tablename__ = "invoices"
    # An invoice number is unique *per vendor* — the duplicate-payment guard (C10).
    __table_args__ = (UniqueConstraint("vendor_id", "invoice_number", name="uq_vendor_invoice_number"),)

    id = Column(String, primary_key=True, default=lambda: new_id("inv"))
    vendor_id = Column(String, ForeignKey("vendors.id"), nullable=False)
    po_id = Column(String, ForeignKey("purchase_orders.id"), nullable=False)
    invoice_number = Column(String, nullable=False)
    amount = Column(MoneyType, nullable=False)
    status = Column(SAEnum(InvoiceStatus), nullable=False, default=InvoiceStatus.PENDING)

    purchase_order = relationship("PurchaseOrder")
    vendor = relationship("Vendor")
    gl_entries = relationship(
        "GLEntry", back_populates="invoice", cascade="all, delete-orphan", order_by="GLEntry.account_code"
    )


class GLEntry(Base):
    """One side of a double-entry posting. Immutable once written (no edit/delete path)."""

    __tablename__ = "gl_entries"

    id = Column(String, primary_key=True, default=lambda: new_id("gl"))
    invoice_id = Column(String, ForeignKey("invoices.id"), nullable=False)
    account_code = Column(String, ForeignKey("accounts.code"), nullable=False)
    debit = Column(MoneyType, nullable=False)
    credit = Column(MoneyType, nullable=False)
    posted_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)

    invoice = relationship("Invoice", back_populates="gl_entries")
