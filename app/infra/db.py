"""
Database wiring: engine, session factory, and the per-request session dependency.

We keep this transport-agnostic. The FastAPI app builds an engine + session factory at
startup (so tests can inject a fresh in-memory database) and stores them on `app.state`.
The `get_session` dependency hands each request a session wrapped in one transaction:
commit on success, roll back on any exception. That gives us atomic mutations — a receipt,
match, or GL posting either fully applies or not at all.
"""
from __future__ import annotations

import os
from collections.abc import Iterator

from fastapi import Request
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

DEFAULT_DATABASE_URL = "sqlite:///./p2p.db"

# In-memory SQLite needs a single shared connection (StaticPool) or each connection would
# get its own empty database. We treat these URLs as the "in-memory" case.
_IN_MEMORY_URLS = {"sqlite://", "sqlite:///:memory:"}


class Base(DeclarativeBase):
    """Declarative base that all ORM models inherit from (models arrive in Slice 1)."""


def make_engine(database_url: str | None = None) -> Engine:
    """Build a SQLAlchemy engine. Defaults to a local SQLite file; tests pass 'sqlite://'."""
    url = database_url or os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL)

    if url in _IN_MEMORY_URLS:
        # check_same_thread=False + StaticPool lets the TestClient's threads share one DB.
        return create_engine(
            url,
            future=True,
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )

    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    return create_engine(url, future=True, connect_args=connect_args)


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Create a session factory. expire_on_commit=False so returned objects stay usable."""
    return sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
        future=True,
    )


def init_db(engine: Engine) -> None:
    """Create tables for every registered model. No-op-safe before models exist."""
    # Importing the models module registers the tables on `Base.metadata`. It does not
    # exist yet in Slice 0, so we guard the import; from Slice 1 on it loads the schema.
    try:
        from app.domain import models  # noqa: F401  (import for side effect: table registration)
    except ImportError:
        pass
    Base.metadata.create_all(bind=engine)


def get_session(request: Request) -> Iterator[Session]:
    """
    FastAPI dependency: yield a session bound to one request-scoped transaction.

    On normal return we commit; on any raised exception we roll back and re-raise so the
    exception handlers can turn it into an error envelope. Either way the session closes.
    """
    factory: sessionmaker[Session] = request.app.state.session_factory
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
