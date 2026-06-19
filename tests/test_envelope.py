"""
Contract tests for the response envelope.

These assert the agent-facing shape holds for success and for the routing error paths that
exist in Slice 0 (unknown route, wrong method). Business-rule error shapes are added with
their endpoints in later slices.
"""
from __future__ import annotations

from app.schemas.common import Envelope


def _assert_envelope_shape(body: dict) -> Envelope:
    # Pydantic will raise if the top-level shape ever drifts from the contract.
    return Envelope.model_validate(body)


def test_healthz_success_envelope(client):
    resp = client.get("/healthz")
    assert resp.status_code == 200
    body = resp.json()
    _assert_envelope_shape(body)
    assert body["ok"] is True
    assert body["error"] is None
    assert body["data"]["status"] == "ok"
    assert body["meta"]["request_id"]
    # The request id is echoed on the response header for tracing.
    assert resp.headers.get("x-request-id")


def test_root_descriptor_envelope(client):
    resp = client.get("/")
    assert resp.status_code == 200
    body = resp.json()
    _assert_envelope_shape(body)
    assert body["data"]["service"] == "Purchase-to-Pay API"


def test_trace_id_is_propagated(client):
    resp = client.get("/healthz", headers={"x-trace-id": "wf_test_123"})
    assert resp.json()["meta"]["trace_id"] == "wf_test_123"
    assert resp.headers.get("x-trace-id") == "wf_test_123"


def test_unknown_route_is_enveloped_not_found(client):
    resp = client.get("/does-not-exist")
    assert resp.status_code == 404
    body = resp.json()
    _assert_envelope_shape(body)
    assert body["ok"] is False
    assert body["data"] is None
    assert body["error"]["code"] == "NOT_FOUND"


def test_wrong_method_is_enveloped_method_not_allowed(client):
    resp = client.post("/healthz")  # healthz is GET-only
    assert resp.status_code == 405
    body = resp.json()
    _assert_envelope_shape(body)
    assert body["error"]["code"] == "METHOD_NOT_ALLOWED"
