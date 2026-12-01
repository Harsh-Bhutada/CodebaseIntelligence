"""FastAPI application factory and lifespan composition for Codebase Intelligence."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from anyio import to_thread
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.dependencies import (
    AppContainer,
    build_container,
    format_sanitized_startup_error,
    make_database_probe,
    make_llm_provider_probe,
    make_vector_store_probe,
    shutdown_container,
)
from app.api.health import router as health_router
from app.api.routes import jobs_router, repositories_router, snapshots_router
from app.api.schemas import API_V1_PREFIX
from app.core.config import Settings, get_settings
from app.core.errors import AppError, ErrorCode, to_error_envelope
from app.core.logging import configure_logging
from app.services.analysis_lifecycle import recover_on_startup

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


def _initialize_lifespan_state(
    cfg: Settings,
    injected_container: AppContainer | None,
) -> AppContainer | None:
    """Synchronous startup helper run inside a worker thread via AnyIO."""
    if injected_container is not None:
        recover_on_startup(
            injected_container.storage,
            injected_container.vector_index,
            injected_container.keyword_index,
            snapshot_retriever=injected_container.retriever,
            has_active_workers=injected_container.analysis_service.has_active_workers,
            warm_active_bm25=False,
        )
        return injected_container

    if not cfg.database_url.get_secret_value().strip():
        return None

    built = build_container(cfg)
    try:
        recover_on_startup(
            built.storage,
            built.vector_index,
            built.keyword_index,
            snapshot_retriever=built.retriever,
            has_active_workers=built.analysis_service.has_active_workers,
            warm_active_bm25=False,
        )
    except Exception:
        shutdown_container(built)
        raise
    return built


def create_app(
    settings: Settings | None = None,
    *,
    container: AppContainer | None = None,
) -> FastAPI:
    """Create and configure the FastAPI modular-monolith application."""
    cfg = settings or get_settings()
    configure_logging(level=cfg.log_level, extra_secrets=cfg.secret_values())

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI) -> AsyncIterator[None]:
        app_instance.state.container = None
        app_instance.state.startup_error = None

        def _current_container() -> AppContainer | None:
            current = getattr(app_instance.state, "container", None)
            return current if isinstance(current, AppContainer) else None

        app_instance.state.database_probe = make_database_probe(_current_container)
        app_instance.state.vector_store_probe = make_vector_store_probe(_current_container)
        app_instance.state.llm_provider_probe = make_llm_provider_probe(_current_container)

        active_container: AppContainer | None = None
        try:
            active_container = await to_thread.run_sync(
                _initialize_lifespan_state,
                cfg,
                container,
            )
            app_instance.state.container = active_container
        except Exception as exc:
            sanitized = format_sanitized_startup_error(exc, cfg)
            app_instance.state.startup_error = sanitized
            logger.error("Application container startup failed: %s", sanitized)

        try:
            yield
        finally:
            if active_container is not None:
                app_instance.state.container = None
                await to_thread.run_sync(shutdown_container, active_container)

    app_instance = FastAPI(
        title=cfg.app_name,
        version=cfg.app_version,
        openapi_url=f"{API_V1_PREFIX}/openapi.json",
        docs_url=f"{API_V1_PREFIX}/docs",
        redoc_url=f"{API_V1_PREFIX}/redoc",
        lifespan=lifespan,
    )
    app_instance.state.settings = cfg
    app_instance.state.container = None
    app_instance.state.startup_error = None

    app_instance.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Accept"],
    )

    @app_instance.exception_handler(AppError)
    def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=exc.to_envelope(extra_secrets=cfg.secret_values()),
        )

    @app_instance.exception_handler(RequestValidationError)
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

    @app_instance.exception_handler(StarletteHTTPException)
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

    @app_instance.exception_handler(Exception)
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

    app_instance.include_router(health_router, prefix=API_V1_PREFIX)
    app_instance.include_router(repositories_router, prefix=API_V1_PREFIX)
    app_instance.include_router(jobs_router, prefix=API_V1_PREFIX)
    app_instance.include_router(snapshots_router, prefix=API_V1_PREFIX)
    return app_instance


app = create_app()
