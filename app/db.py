"""Database setup: a single in-memory SQLite database (REQUIREMENTS.md C5 / Non-Goals).

In-memory means zero infrastructure to install and a clean slate on every boot, which we
re-seed deterministically (see ``app/seed.py``, added in Step 3). Models are added in Step 3.
"""
from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker
from sqlalchemy.pool import StaticPool

# Notes for a reader new to SQLAlchemy/SQLite:
# - "sqlite://" (no path) is an in-memory database.
# - check_same_thread=False lets the dev server's worker threads share the one connection.
# - StaticPool keeps a *single* underlying connection alive; without it, each new connection
#   would open its own empty in-memory database and we'd "lose" the seeded data.
engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)

# A session is one unit of work against the database. expire_on_commit=False keeps attribute
# values readable after commit (handy when we serialize an object right after saving it).
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

# All ORM model classes (added in Step 3) inherit from this Base.
Base = declarative_base()
