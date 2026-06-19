"""Step 1 (C1): prove the AppError -> envelope exception handler renders the error shape.

We register a throwaway route that deliberately raises an ``AppError`` so we can verify the
global handler's output without depending on any real endpoint (those arrive in later steps).
"""
from __future__ import annotations

from fastapi.testclient import TestClient
from starlette.requests import Request

from app.domain.errors import AppError
from app.main import create_app


def test_app_error_renders_envelope():
    app = create_app()

    @app.get("/_boom")
    async def boom(request: Request):  # pragma: no cover - exercised via the client below
        raise AppError("PO_NOT_FOUND", details={"id": "nope"})

    client = TestClient(app)
    r = client.get("/_boom")

    assert r.status_code == 404
    body = r.json()
    assert body["data"] is None
    assert body["error"]["code"] == "PO_NOT_FOUND"
    assert body["error"]["message"]  # non-empty
    assert body["error"]["hint"]  # non-empty
    assert body["error"]["details"] == {"id": "nope"}
    # trace_id present in the body and matching the response header
    assert body["meta"]["trace_id"]
    assert r.headers["x-trace-id"] == body["meta"]["trace_id"]


def test_unregistered_code_fails_loudly():
    # Raising a code that is not in the registry must blow up at raise time (so an
    # undocumented code can never reach the agent contract).
    import pytest

    with pytest.raises(KeyError):
        AppError("NOT_A_REAL_CODE")
