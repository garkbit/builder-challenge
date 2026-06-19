"""FastAPI application wiring — the transport-layer entry point.

This module only *assembles* the app: the trace middleware, the ``AppError`` → envelope
exception handler, and the routers. All business logic lives in ``app/services`` and
``app/domain`` (added in later steps) and is never written here.
"""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse

from app.api import health, invoices, purchase_orders, skus, vendors
from app.api.envelope import error_from_code
from app.db import Base, make_engine, make_session_factory
from app.domain import models  # noqa: F401 - import registers ORM tables on Base.metadata
from app.domain.errors import AppError
from app.domain.idempotency import IdempotencyStore
from app.observability import TraceMiddleware
from app.seed import seed

# Map the HTTP statuses the framework raises on its own to our documented codes, so even
# framework errors come back in the C1 envelope.
_HTTP_STATUS_TO_CODE = {400: "VALIDATION_ERROR", 404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}


def create_app() -> FastAPI:
    """Build and return the FastAPI app. A factory (rather than a module-level singleton)
    so tests can spin up a fresh, isolated app instance."""
    app = FastAPI(title="Purchase-to-Pay API")
    app.add_middleware(TraceMiddleware)

    # Build this app instance's own in-memory database, create the schema, and seed it.
    # A per-app engine keeps tests fully isolated from one another.
    engine = make_engine()
    Base.metadata.create_all(engine)
    app.state.session_factory = make_session_factory(engine)
    with app.state.session_factory() as db:
        seed(db)

    # In-memory idempotency store, scoped to this app instance (process lifetime).
    app.state.idempotency_store = IdempotencyStore()

    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        # Record the code on request.state so the trace middleware logs it, then render the
        # standard error envelope. This is the *only* place an AppError becomes an HTTP
        # response — endpoints and services stay free of transport concerns.
        request.state.error_code = exc.code
        return error_from_code(request, exc.code, details=exc.details)

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        # Unknown route (404), wrong method (405), etc. — re-render in the envelope rather
        # than letting FastAPI return its default {"detail": ...} shape (C1: every response).
        code = _HTTP_STATUS_TO_CODE.get(exc.status_code, "INTERNAL_ERROR")
        request.state.error_code = code
        return error_from_code(request, code, status_code=exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        # Malformed/typed-wrong request body. FastAPI raises 422; C1's status discipline puts
        # malformed input at 400. We surface the field-level errors in `details` so an agent
        # can self-correct. jsonable_encoder makes the error list JSON-safe.
        request.state.error_code = "VALIDATION_ERROR"
        return error_from_code(
            request, "VALIDATION_ERROR", details={"errors": jsonable_encoder(exc.errors())}
        )

    app.include_router(health.router)
    app.include_router(vendors.router)
    app.include_router(skus.router)
    app.include_router(purchase_orders.router)
    app.include_router(invoices.router)
    return app


# The ASGI entry point used by uvicorn: `uvicorn app.main:app`.
app = create_app()
