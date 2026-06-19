"""
Chart of accounts and the category -> expense-account mapping.

In double-entry accounting every posting touches two accounts. For approving a vendor
invoice we use:
  - the AP Control account (a liability — money we owe), and
  - an Expense account chosen by the vendor's category (the cost we incurred).

Account codes are plain strings here (no separate Account table) to keep the build small;
that is enough to post balanced GL entries and explain them.
"""
from __future__ import annotations

from app.domain.enums import VendorCategory

# Liability account that accumulates everything we owe suppliers.
AP_CONTROL_ACCOUNT = "2000"

# Each vendor category books its cost to a different expense account.
EXPENSE_ACCOUNTS: dict[VendorCategory, str] = {
    VendorCategory.MATERIALS: "5010",
    VendorCategory.LUMBER: "5020",
}

# Used when a vendor has no/unknown category, so we never crash on a lookup.
FALLBACK_EXPENSE_ACCOUNT = "5090"

# Human-readable names, handy in API responses and logs.
ACCOUNT_NAMES: dict[str, str] = {
    AP_CONTROL_ACCOUNT: "AP Control",
    "5010": "Materials Expense",
    "5020": "Lumber Expense",
    FALLBACK_EXPENSE_ACCOUNT: "Uncategorised Expense",
}


def expense_account_for(category: VendorCategory | None) -> str:
    """Return the expense account code for a vendor category, falling back to 5090."""
    if category is None:
        return FALLBACK_EXPENSE_ACCOUNT
    return EXPENSE_ACCOUNTS.get(category, FALLBACK_EXPENSE_ACCOUNT)


def account_name(code: str) -> str:
    """Look up a friendly account name; default to the code itself if unknown."""
    return ACCOUNT_NAMES.get(code, code)
