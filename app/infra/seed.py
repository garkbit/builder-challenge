"""
Startup seed data.

Filled out in Slice 1 once the ORM models exist: it will insert a few demo vendors (one
deliberately inactive, so the "inactive vendor cannot order" rule is demoable immediately)
and reference SKUs. Until then this is a safe no-op.
"""
from __future__ import annotations

from sqlalchemy.orm import Session


def seed_if_empty(session: Session) -> None:
    """Insert demo data when the relevant tables are empty. No-op until Slice 1."""
    return None
