"""
Custom SQLAlchemy column type for money.

SQLite has no exact decimal column type — its NUMERIC affinity falls back to binary floats,
which would reintroduce the cent-drift we are trying to avoid. So we store money as a fixed
2-decimal-place *string* ("12.50") and convert back to `Decimal` on the way out. That keeps
money exact end-to-end, including in the database.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Optional

from sqlalchemy import String
from sqlalchemy.types import TypeDecorator

from app.domain.money import format_money


class MoneyType(TypeDecorator):
    impl = String
    cache_ok = True  # tells SQLAlchemy this type is safe to cache in compiled statements

    def process_bind_param(self, value: Optional[Decimal], dialect) -> Optional[str]:
        # Going into the database: render as a canonical 2dp string.
        if value is None:
            return None
        if not isinstance(value, Decimal):
            value = Decimal(str(value))
        return format_money(value)

    def process_result_value(self, value: Optional[str], dialect) -> Optional[Decimal]:
        # Coming out of the database: parse back to an exact Decimal.
        if value is None:
            return None
        return Decimal(value)
