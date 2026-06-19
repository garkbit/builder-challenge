"""Database setup: a single in-memory SQLite database per app instance (REQUIREMENTS.md C5).

In-memory means zero infrastructure and a clean slate on every boot, re-seeded
deterministically (see ``app/seed.py``). We build the engine *per app instance* (in
``create_app``) rather than as a module-level global, so each test gets a fully isolated
database.
"""
from __future__ import annotations

from decimal import Decimal

from sqlalchemy import String, create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, declarative_base, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import TypeDecorator
from starlette.requests import Request

# All ORM model classes (see app/domain/models.py) inherit from this Base.
Base = declarative_base()


class MoneyType(TypeDecorator):
    """Store money as TEXT and load it back as an exact ``Decimal``.

    Why not SQLAlchemy's ``Numeric``? SQLite has no real decimal type — it would round-trip a
    NUMERIC column through a binary ``float``, which can silently corrupt cents. Persisting the
    ``Decimal`` as its string form (e.g. ``"1250.00"``) keeps money exact, with no float ever
    involved (CLAUDE.md: money is always Decimal, never float).
    """

    impl = String
    cache_ok = True

    # WARNING (for a future maintainer): because money is stored as TEXT, SQL comparisons and
    # ordering on a MoneyType column are LEXICOGRAPHIC, not numeric — e.g. "100000.00" sorts
    # *before* "12.50", and `WHERE amount > '9.00'` silently drops "12.50"/"89.99". NEVER do
    # money comparisons, ORDER BY, or SUM on these columns in SQL. Load the rows and compare /
    # aggregate in Python with Decimal (the dataset is small and bounded). See
    # tests/test_persistence_internals.py for a test that pins this hazard.
    def process_bind_param(self, value, dialect):
        # Python value -> database. value is a Decimal (or None).
        return None if value is None else str(value)

    def process_result_value(self, value, dialect):
        # Database -> Python value, as an exact Decimal.
        return None if value is None else Decimal(value)


def make_engine() -> Engine:
    """Create a fresh in-memory SQLite engine.

    - ``check_same_thread=False`` lets the dev server's worker threads share the connection.
    - ``StaticPool`` keeps a *single* underlying connection alive; without it, each new
      connection would open its own empty in-memory database and we'd "lose" the seeded data.
    """
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    # SQLite does NOT enforce foreign keys unless told to, per connection. Turn it on so a
    # bug or hostile caller can't persist orphan rows (a PO/invoice/GL entry pointing at a
    # vendor/PO/account that doesn't exist) — a DB-level backstop behind our code checks.
    @event.listens_for(engine, "connect")
    def _enable_sqlite_fk(dbapi_connection, _connection_record):  # pragma: no cover - trivial
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    return engine


def make_session_factory(engine: Engine) -> sessionmaker:
    """A factory that produces sessions (one unit of work each). ``expire_on_commit=False``
    keeps attribute values readable after commit (handy when serializing right after saving)."""
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, class_=Session)


def get_db(request: Request):
    """FastAPI dependency: yield a database session bound to this app's engine, and always
    close it. Endpoints declare ``db: Session = Depends(get_db)``."""
    factory = request.app.state.session_factory
    db = factory()
    try:
        yield db
    finally:
        # Defensive: discard any uncommitted unit of work before closing, so a service that
        # raised mid-mutation can never leak a partial write even if sessions are ever pooled.
        db.rollback()
        db.close()
