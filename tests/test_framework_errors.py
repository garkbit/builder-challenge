"""Step 1 (C1): framework-generated errors must also use the envelope.

The "contract spine" promise is that *every* response — not just the ones our own code
produces — comes back in the {data, meta, error} shape with a trace id. These tests pin the
404 / 405 / 422 / 500 paths that FastAPI would otherwise answer with its default
``{"detail": ...}`` body.
"""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel
from starlette.requests import Request

from app.main import create_app


def _assert_envelope(body: dict, code: str):
    assert body["data"] is None
    assert body["error"]["code"] == code
    assert body["error"]["message"] and body["error"]["hint"]
    assert body["meta"]["trace_id"]


def test_unknown_route_is_envelope(client):
    r = client.get("/no-such-route")
    assert r.status_code == 404
    _assert_envelope(r.json(), "NOT_FOUND")
    assert r.headers["x-trace-id"]


def test_method_not_allowed_is_envelope(client):
    r = client.post("/health")  # /health is GET-only
    assert r.status_code == 405
    _assert_envelope(r.json(), "METHOD_NOT_ALLOWED")


def test_unhandled_exception_is_traced_envelope():
    app = create_app()

    @app.get("/_crash")
    async def crash(request: Request):  # pragma: no cover - exercised via client
        raise ValueError("boom")  # a genuine bug, not an AppError

    client = TestClient(app, raise_server_exceptions=False)
    r = client.get("/_crash")
    assert r.status_code == 500
    body = r.json()
    _assert_envelope(body, "INTERNAL_ERROR")
    # The crash is still traced (header present) and leaks no internal detail.
    assert r.headers["x-trace-id"]
    assert "boom" not in r.text


def test_request_validation_is_400_envelope():
    app = create_app()

    class Body(BaseModel):
        qty: int

    @app.post("/_needs_body")
    async def needs_body(body: Body, request: Request):  # pragma: no cover
        return {"ok": True}

    client = TestClient(app)
    r = client.post("/_needs_body", json={"qty": "not-an-int"})
    assert r.status_code == 400  # C1 maps malformed input to 400, not FastAPI's default 422
    body = r.json()
    _assert_envelope(body, "VALIDATION_ERROR")
    assert body["error"]["details"]["errors"]  # field-level errors surfaced for self-correction
