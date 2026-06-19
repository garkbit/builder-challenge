"""
ORM models — the relational shape of the P2P domain.

Relationships:
  Vendor 1—* PurchaseOrder 1—* POLineItem
  PurchaseOrder 1—* GoodsReceipt 1—* GoodsReceiptLine (each line points back at a POLineItem)
  (Invoice and GLEntry arrive in later slices.)

Money columns use `MoneyType` so they are stored exactly (as 2dp strings) and read back as
`Decimal`. `qty_received` on a line is a server-owned running total — it is only ever changed
by posting a goods receipt, never set directly by a caller.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.domain.enums import InvoiceStatus, PaymentTerms, POStatus, VendorCategory
from app.infra.db import Base
from app.infra.sqltypes import MoneyType


def utcnow() -> datetime:
    """Timezone-aware 'now'. Centralised so it is easy to stub in tests later if needed."""
    return datetime.now(timezone.utc)


class Vendor(Base):
    __tablename__ = "vendors"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    payment_terms: Mapped[PaymentTerms] = mapped_column(SAEnum(PaymentTerms), nullable=False)
    category: Mapped[VendorCategory] = mapped_column(
        SAEnum(VendorCategory), nullable=False, default=VendorCategory.UNCATEGORISED
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Nullable: only used by the stretch credit-limit feature.
    credit_limit: Mapped[Decimal | None] = mapped_column(MoneyType, nullable=True)


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.id"), nullable=False)
    status: Mapped[POStatus] = mapped_column(
        SAEnum(POStatus), nullable=False, default=POStatus.DRAFT
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)

    vendor: Mapped[Vendor] = relationship(lazy="joined")
    lines: Mapped[list["POLineItem"]] = relationship(
        back_populates="purchase_order",
        cascade="all, delete-orphan",
        order_by="POLineItem.id",
    )
    receipts: Mapped[list["GoodsReceipt"]] = relationship(
        back_populates="purchase_order", cascade="all, delete-orphan"
    )


class POLineItem(Base):
    __tablename__ = "po_line_items"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    po_id: Mapped[str] = mapped_column(ForeignKey("purchase_orders.id"), nullable=False)
    sku: Mapped[str] = mapped_column(String, nullable=False)
    description: Mapped[str] = mapped_column(String, nullable=False)
    qty_ordered: Mapped[int] = mapped_column(Integer, nullable=False)
    # Running total of goods received against this line; only the receive flow changes it.
    qty_received: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    unit_cost: Mapped[Decimal] = mapped_column(MoneyType, nullable=False)

    purchase_order: Mapped[PurchaseOrder] = relationship(back_populates="lines")


class GoodsReceipt(Base):
    __tablename__ = "goods_receipts"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    po_id: Mapped[str] = mapped_column(ForeignKey("purchase_orders.id"), nullable=False)
    received_by: Mapped[str] = mapped_column(String, nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)

    purchase_order: Mapped[PurchaseOrder] = relationship(back_populates="receipts")
    lines: Mapped[list["GoodsReceiptLine"]] = relationship(
        back_populates="receipt", cascade="all, delete-orphan"
    )


class GoodsReceiptLine(Base):
    __tablename__ = "goods_receipt_lines"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    receipt_id: Mapped[str] = mapped_column(ForeignKey("goods_receipts.id"), nullable=False)
    po_line_id: Mapped[str] = mapped_column(ForeignKey("po_line_items.id"), nullable=False)
    # Quantity received in THIS receipt event (not the running total).
    qty_received: Mapped[int] = mapped_column(Integer, nullable=False)

    receipt: Mapped[GoodsReceipt] = relationship(back_populates="lines")


class Invoice(Base):
    __tablename__ = "invoices"
    # An invoice number must be unique per vendor — the same number can legitimately appear
    # for two different vendors, but never twice for one (that would be double-billing).
    __table_args__ = (
        UniqueConstraint("vendor_id", "invoice_number", name="uq_invoice_vendor_number"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.id"), nullable=False)
    po_id: Mapped[str] = mapped_column(ForeignKey("purchase_orders.id"), nullable=False)
    invoice_number: Mapped[str] = mapped_column(String, nullable=False)
    amount: Mapped[Decimal] = mapped_column(MoneyType, nullable=False)
    status: Mapped[InvoiceStatus] = mapped_column(
        SAEnum(InvoiceStatus), nullable=False, default=InvoiceStatus.PENDING
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)

    vendor: Mapped[Vendor] = relationship()
    purchase_order: Mapped[PurchaseOrder] = relationship()
    # GL entries are attached when the invoice is approved (Slice 3).
    gl_entries: Mapped[list["GLEntry"]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan"
    )


class GLEntry(Base):
    """
    A single general-ledger posting line. Double-entry means an approval creates two of these
    (one debit, one credit) that sum to zero. Defined here so the invoice relationship resolves;
    it is populated by the approval flow in Slice 3.
    """

    __tablename__ = "gl_entries"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoices.id"), nullable=False)
    account_code: Mapped[str] = mapped_column(String, nullable=False)
    debit: Mapped[Decimal] = mapped_column(MoneyType, nullable=False)
    credit: Mapped[Decimal] = mapped_column(MoneyType, nullable=False)
    posted_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)

    invoice: Mapped[Invoice] = relationship(back_populates="gl_entries")
