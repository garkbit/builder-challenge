"""
Application factory and cross-cutting wiring.

`create_app()` builds the FastAPI app: database engine + session factory, idempotency store,
request-correlation middleware, the exception handlers that turn every error into the standard
envelope, and (from Slice 1) the domain routers. Tests call `create_app(database_url="sqlite://")`
to get an isolated in-memory database per test.
"""
from __future__ import annotations

import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.domain.errors import DomainError, ErrorCode, InternalError, ValidationError
from app.infra.db import init_db, make_engine, make_session_factory
from app.infra.idempotency import IdempotencyStore
from app.infra.logging import (
    configure_logging,
    get_logger,
    log_event,
    request_id_var,
    trace_id_var,
)
from app.schemas.common import AppJSONResponse, failure, failure_from, success


def _format_validation_errors(errors: list[dict]) -> list[dict]:
    """Flatten Pydantic/FastAPI validation errors into a compact, agent-friendly list."""
    formatted = []
    for err in errors:
        location = err.get("loc", [])
        formatted.append(
            {
                "field": ".".join(str(part) for part in location),
                "message": err.get("msg"),
                "type": err.get("type"),
            }
        )
    return formatted


def create_app(*, database_url: str | None = None, seed: bool = True) -> FastAPI:
    configure_logging()
    logger = get_logger()

    app = FastAPI(
        title="Purchase-to-Pay API",
        version="0.1.0",
        description="Agent-first P2P API: PO lifecycle, 3-way invoice match, GL posting.",
        default_response_class=AppJSONResponse,
    )

    # --- per-app state: DB + idempotency (kept on app.state so tests get fresh instances) ---
    engine = make_engine(database_url)
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)
    app.state.idempotency = IdempotencyStore()

    init_db(engine)
    if seed:
        from app.infra.seed import seed_if_empty

        with app.state.session_factory() as session:
            seed_if_empty(session)
            session.commit()

    # --- middleware: assign correlation ids, log start/end, echo ids on the response ---
    @app.middleware("http")
    async def correlation_middleware(request: Request, call_next):
        # Honour a caller-supplied request id, else mint one. trace_id is optional.
        request_id = request.headers.get("x-request-id") or f"req_{uuid.uuid4().hex[:12]}"
        trace_id = request.headers.get("x-trace-id")
        request_id_var.set(request_id)
        trace_id_var.set(trace_id)

        log_event(logger, "request.start", method=request.method, path=request.url.path)
        response = await call_next(request)

        response.headers["x-request-id"] = request_id
        if trace_id:
            response.headers["x-trace-id"] = trace_id
        log_event(
            logger,
            "request.end",
            method=request.method,
            path=request.url.path,
            status=response.status_code,
        )
        return response

    # --- exception handlers: every error becomes the standard envelope ---
    @app.exception_handler(DomainError)
    async def handle_domain_error(request: Request, exc: DomainError):
        log_event(logger, "domain.error", code=exc.code.value, path=request.url.path)
        return failure(exc)

    @app.exception_handler(RequestValidationError)
    async def handle_request_validation(request: Request, exc: RequestValidationError):
        # Re-shape FastAPI's raw 422 into our envelope so agents see a consistent contract.
        err = ValidationError(
            "Request failed validation.",
            details={"errors": _format_validation_errors(exc.errors())},
        )
        return failure(err)

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(request: Request, exc: StarletteHTTPException):
        # Unknown route / wrong method -> consistent envelope instead of default HTML.
        code_by_status = {
            404: ErrorCode.NOT_FOUND,
            405: ErrorCode.METHOD_NOT_ALLOWED,
        }
        code = code_by_status.get(exc.status_code, ErrorCode.VALIDATION_ERROR)
        return failure_from(
            code=code.value,
            message=str(exc.detail),
            status_code=exc.status_code,
        )

    @app.exception_handler(Exception)
    async def handle_unexpected(request: Request, exc: Exception):
        # Genuine bug: log the detail, return a generic 500 that leaks nothing.
        logger.exception("unexpected error handling %s %s", request.method, request.url.path)
        return failure(InternalError())

    # --- operational endpoints ---
    @app.get("/healthz")
    async def healthz():
        return success({"status": "ok"})

    @app.get("/")
    async def root():
        return success(
            {
                "service": app.title,
                "version": app.version,
                "openapi": "/openapi.json",
                "docs": "/docs",
            }
        )

    # --- domain routers ---
    from app.api import catalog, invoices, purchase_orders, vendors

    app.include_router(purchase_orders.router)
    app.include_router(invoices.router)
    app.include_router(vendors.router)
    app.include_router(catalog.router)

    return app


# Module-level app for `uvicorn app.main:app`.
app = create_app()
