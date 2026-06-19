"""
Readable, prefixed resource ids (e.g. `po_a1b2c3d4e5`).

Prefixes make ids self-describing in agent traces and logs — you can tell a purchase order
(`po_…`) from an invoice (`inv_…`) at a glance — while the random suffix keeps them unique
and unguessable.
"""
from __future__ import annotations

import uuid


def new_id(prefix: str) -> str:
    """Return a new id like '<prefix>_<10 hex chars>'."""
    return f"{prefix}_{uuid.uuid4().hex[:10]}"
