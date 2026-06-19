"""
Enumerations for the P2P domain.

Each enum inherits from `str` as well as `Enum`. That means a member like
`POStatus.DRAFT` behaves as the string "DRAFT" (so it serialises straight to JSON and can
be compared with "DRAFT"), while still giving us a fixed, typo-proof set of allowed values.
"""
from __future__ import annotations

from enum import Enum


class PaymentTerms(str, Enum):
    """How long the vendor gives us to pay after invoicing (NET30 = 30 days)."""

    NET30 = "NET30"
    NET60 = "NET60"


class VendorCategory(str, Enum):
    """
    Vendor category drives which Expense account we credit/debit in the general ledger.
    Keep this small; UNCATEGORISED is the safe fallback if a vendor has no category set.
    """

    MATERIALS = "MATERIALS"
    LUMBER = "LUMBER"
    UNCATEGORISED = "UNCATEGORISED"


class POStatus(str, Enum):
    """
    Purchase order lifecycle.
      DRAFT      -> created, not yet released
      SUBMITTED  -> released to the vendor; goods can be received
      RECEIVED   -> every line fully received
      CLOSED     -> terminal; fully received and all invoices paid
    """

    DRAFT = "DRAFT"
    SUBMITTED = "SUBMITTED"
    RECEIVED = "RECEIVED"
    CLOSED = "CLOSED"


class InvoiceStatus(str, Enum):
    """
    Invoice lifecycle.
      PENDING   -> created, not yet matched
      MATCHED   -> passed the 3-way match
      APPROVED  -> matched and posted to the general ledger (a real liability)
      PAID      -> settled
    """

    PENDING = "PENDING"
    MATCHED = "MATCHED"
    APPROVED = "APPROVED"
    PAID = "PAID"
