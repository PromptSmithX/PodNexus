import re
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any
from uuid import uuid4

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException
from starlette.middleware.cors import CORSMiddleware

from app.api.ai_status import router as ai_status_router
from app.api.artwork import router as artwork_router
from app.api.auth import APISettings, AuthenticationNotConfigured, require_auth_configuration
from app.api.automation import router as automation_router
from app.api.development_runs import router as development_runs_router
from app.api.face_swap import router as face_swap_router
from app.api.ideas import router as ideas_router
from app.api.images import router as images_router
from app.api.intelligence import router as intelligence_router
from app.api.routes import router
from app.api.run_control import RunControlFailure
from app.api.setup import router as setup_router
from app.api.suppliers import router as suppliers_router
from app.core.logging import configure_logging
from app.crawlers.base.errors import AccessDenied, CrawlError, PolicyBlocked
from app.crawlers.pipeline.registry import register_default_adapters
from app.schemas.api import ErrorEnvelope


def error_response(
    request: Request, status: int, code: str, message: str, details: Any = None
) -> JSONResponse:
    request_id = getattr(request.state, "request_id", str(uuid4()))
    envelope = ErrorEnvelope(code=code, message=message, details=details, request_id=request_id)
    headers = {"X-Request-ID": request_id}
    if getattr(request.state, "demo_mode", False):
        headers["X-Demo-Mode"] = "true"
    # Unhandled exceptions are rendered outside Starlette's CORS middleware.
    if status == 500 and request.headers.get("Origin") == APISettings().frontend_origin:
        headers.update(
            {
                "Access-Control-Allow-Origin": APISettings().frontend_origin,
                "Access-Control-Expose-Headers": "X-Request-ID, X-Demo-Mode",
                "Vary": "Origin",
            }
        )
    return JSONResponse(
        status_code=status,
        content=envelope.model_dump(mode="json"),
        headers=headers,
    )


def create_app() -> FastAPI:
    configure_logging()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        register_default_adapters()
        settings = APISettings()
        if settings.app_env != "development" and not settings.api_keys.strip():
            structlog.get_logger().warning(
                "auth_not_configured",
                message="API_KEYS is not configured; only GET /api/v1/health is available",
            )
        yield

    app = FastAPI(
        title="POD Intelligence Studio",
        version="0.1.0",
        lifespan=lifespan,
        description="Foundation contracts; business endpoints return 501 until M1–M3.",
    )

    @app.middleware("http")
    async def authentication_configuration(
        request: Request, call_next: Callable[[Request], Awaitable[Any]]
    ) -> Any:
        if request.method != "GET" or request.url.path != "/api/v1/health":
            try:
                require_auth_configuration(APISettings())
            except AuthenticationNotConfigured as exc:
                return error_response(request, exc.status_code, exc.code, str(exc.detail))
        return await call_next(request)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[APISettings().frontend_origin],
        allow_methods=["GET", "POST", "PUT", "PATCH", "OPTIONS"],
        allow_headers=["X-API-Key", "X-Request-ID", "Content-Type", "Idempotency-Key"],
        expose_headers=["X-Request-ID", "X-Demo-Mode"],
    )

    @app.middleware("http")
    async def request_id(request: Request, call_next: Callable[[Request], Awaitable[Any]]) -> Any:
        supplied = request.headers.get("X-Request-ID", "")
        request.state.request_id = (
            supplied if re.fullmatch(r"[A-Za-z0-9_-]{1,80}", supplied) else str(uuid4())
        )
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=request.state.request_id)
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        if getattr(request.state, "demo_mode", False):
            response.headers["X-Demo-Mode"] = "true"
        return response

    @app.exception_handler(RunControlFailure)
    async def run_control_error(request: Request, exc: RunControlFailure) -> JSONResponse:
        return error_response(request, exc.status_code, exc.code, exc.message, exc.details)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        return error_response(
            request,
            exc.status_code,
            exc.code if isinstance(exc, AuthenticationNotConfigured) else f"http_{exc.status_code}",
            str(exc.detail) if isinstance(exc.detail, str) else "Request failed",
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        details = [
            {"location": list(error["loc"]), "type": error["type"]} for error in exc.errors()
        ]
        return error_response(request, 422, "validation_error", "Invalid request", details)

    @app.exception_handler(CrawlError)
    async def crawl_error(request: Request, exc: CrawlError) -> JSONResponse:
        status = 403 if isinstance(exc, (AccessDenied, PolicyBlocked)) else 502
        return error_response(request, status, exc.code, str(exc))

    @app.exception_handler(Exception)
    async def internal_error(request: Request, exc: Exception) -> JSONResponse:
        structlog.get_logger().error("unhandled_error", exception_type=type(exc).__name__)
        return error_response(request, 500, "internal_error", "Internal server error")

    app.include_router(router, prefix="/api/v1")
    app.include_router(images_router, prefix="/api/v1")
    app.include_router(intelligence_router, prefix="/api/v1")
    app.include_router(suppliers_router, prefix="/api/v1")
    app.include_router(ideas_router, prefix="/api/v1")
    app.include_router(development_runs_router, prefix="/api/v1")
    app.include_router(ai_status_router, prefix="/api/v1")
    app.include_router(setup_router, prefix="/api/v1")
    app.include_router(artwork_router, prefix="/api/v1")
    app.include_router(automation_router, prefix="/api/v1")
    app.include_router(face_swap_router, prefix="/api/v1")
    return app


app = create_app()
