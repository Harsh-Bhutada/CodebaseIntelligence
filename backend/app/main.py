"""FastAPI application factory for the Codebase Intelligence Platform."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.health import router as health_router
from app.api.schemas import API_V1_PREFIX
from app.core.config import Settings, get_settings
from app.core.errors import AppError, ErrorCode, to_error_envelope
from app.core.logging import configure_logging

logger = logging.getLogger(__name__)


def _sanitize_validation_errors(errors: Any) -> list[dict[str, Any]]:
    sanitized: list[dict[str, Any]] = []
    if not isinstance(errors, list):
        return sanitized
    for err in errors:
        if isinstance(err, dict):
            sanitized.append(
                {
                    "loc": [str(part) for part in err.get("loc", ())],
                    "msg": str(err.get("msg", "Invalid value")),
                    "type": str(err.get("type", "value_error")),
                }
            )
    return sanitized


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI modular-monolith application."""
    cfg = settings or get_settings()
    configure_logging(level=cfg.log_level, extra_secrets=cfg.secret_values())

    app = FastAPI(
        title=cfg.app_name,
        version=cfg.app_version,
        openapi_url=f"{API_V1_PREFIX}/openapi.json",
        docs_url=f"{API_V1_PREFIX}/docs",
        redoc_url=f"{API_V1_PREFIX}/redoc",
    )
    app.state.settings = cfg

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Accept"],
    )

    @app.exception_handler(AppError)
    def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=exc.to_envelope(extra_secrets=cfg.secret_values()),
        )

    @app.exception_handler(RequestValidationError)
    def handle_validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content=to_error_envelope(
                ErrorCode.VALIDATION_ERROR,
                "Request schema validation failed.",
                details={"errors": _sanitize_validation_errors(exc.errors())},
                extra_secrets=cfg.secret_values(),
            ),
        )

    @app.exception_handler(StarletteHTTPException)
    def handle_http_exception(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = ErrorCode.NOT_FOUND if exc.status_code == 404 else ErrorCode.INVALID_INPUT
        return JSONResponse(
            status_code=exc.status_code,
            content=to_error_envelope(
                code,
                str(exc.detail),
                extra_secrets=cfg.secret_values(),
            ),
        )

    @app.exception_handler(Exception)
    def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled backend exception", exc_info=exc)
        return JSONResponse(
            status_code=500,
            content=to_error_envelope(
                ErrorCode.INTERNAL_ERROR,
                "An unexpected internal error occurred.",
                extra_secrets=cfg.secret_values(),
            ),
        )

    app.include_router(health_router, prefix=API_V1_PREFIX)
    return app


app = create_app()
