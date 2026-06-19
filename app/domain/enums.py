"""Enumerated states and categories used across the domain.

Each inherits from ``str`` so the values serialize directly to their string form in JSON
(e.g. ``POStatus.DRAFT`` -> ``"DRAFT"``) and compare equal to those strings.
"""
from __future__ import annotations

import enum


class POStatus(str, enum.Enum):
    """Purchase-order lifecycle (REQUIREMENTS.md PO Lifecycle).

    DRAFT -> SUBMITTED -> RECEIVED -> CLOSED. There is no PARTIAL status; partial receipts are
    tracked per line item, and the PO stays SUBMITTED until every line is fully received.
    """

    DRAFT = "DRAFT"
    SUBMITTED = "SUBMITTED"
    RECEIVED = "RECEIVED"
    CLOSED = "CLOSED"


class InvoiceStatus(str, enum.Enum):
    """Invoice lifecycle. PENDING -> MATCHED -> APPROVED. PAID exists in the model but is
    never set by the core build (no payment endpoint)."""

    PENDING = "PENDING"
    MATCHED = "MATCHED"
    APPROVED = "APPROVED"
    PAID = "PAID"


class VendorCategory(str, enum.Enum):
    """Drives which expense account a vendor's invoices post to (GL posting, C12)."""

    MATERIALS = "MATERIALS"
    SERVICES = "SERVICES"


class AccountType(str, enum.Enum):
    """Chart-of-accounts classification."""

    LIABILITY = "LIABILITY"
    EXPENSE = "EXPENSE"


class ReceiptStatus(str, enum.Enum):
    """Per-line receipt progress shown in PO detail (C9)."""

    NOT_RECEIVED = "NOT_RECEIVED"
    PARTIAL = "PARTIAL"
    RECEIVED = "RECEIVED"
