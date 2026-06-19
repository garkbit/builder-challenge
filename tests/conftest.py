"""Shared pytest fixtures."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture
def client() -> TestClient:
    """A TestClient backed by a fresh app instance (and, from Step 3, a freshly seeded
    in-memory database) so each test is isolated."""
    return TestClient(create_app())
