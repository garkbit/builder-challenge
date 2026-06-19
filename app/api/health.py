"""Liveness probe (REQUIREMENTS.md C5)."""
from __future__ import annotations

from fastapi import APIRouter
from starlette.requests import Request

from app.api.envelope import ok

router = APIRouter()


@router.get("/health")
async def health(request: Request):
    # Static liveness check: if the process can answer at all, it is alive. We do not probe
    # dependencies — the app is a single in-memory process, so there is nothing external to
    # check. Returns the full C1 envelope (so even /health carries a trace_id).
    return ok(request, {"status": "ok"})
