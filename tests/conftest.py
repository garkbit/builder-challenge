"""
Shared pytest fixtures.

Each test gets its own app backed by a fresh in-memory SQLite database, so tests are fully
isolated and never touch the developer's local `p2p.db` file.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture
def app():
    # "sqlite://" is an in-memory database; create_app builds the schema and seeds it.
    return create_app(database_url="sqlite://", seed=True)


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client
