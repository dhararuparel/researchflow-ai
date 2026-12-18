"""FastAPI application factory and ASGI entry point for ResearchFlow AI."""

from __future__ import annotations

from contextlib import asynccontextmanager
import os
from typing import Any, Callable, Sequence

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.manager import ResearchJobManager
from app.api.routes import router
from app.config import Settings, load_settings

DEFAULT_CORS_ORIGINS = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]


def _resolve_cors_origins(explicit_origins: Sequence[str] | None) -> list[str]:
    if explicit_origins is not None:
        return [origin.strip() for origin in explicit_origins if origin.strip()]

    raw_env = os.getenv("CORS_ORIGINS", "").strip()
    if raw_env:
        parsed = [origin.strip() for origin in raw_env.split(",") if origin.strip()]
        if parsed:
            return parsed

    return list(DEFAULT_CORS_ORIGINS)


def create_app(
    *,
    settings_loader: Callable[[], Settings] = load_settings,
    workflow_factory: Callable[[Settings], Any] | None = None,
    max_concurrent_jobs: int = 3,
    heartbeat_seconds: float = 15.0,
    cors_origins: Sequence[str] | None = None,
) -> FastAPI:
    """Create and configure the ResearchFlow AI FastAPI application."""
    manager = ResearchJobManager(
        settings_loader=settings_loader,
        workflow_factory=workflow_factory,
        max_concurrent_jobs=max_concurrent_jobs,
    )

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI):
        yield
        app_instance.state.job_manager.shutdown()

    application = FastAPI(
        title="ResearchFlow AI API",
        version="3.0.0",
        description="Backend API for the three-agent LangGraph research platform.",
        lifespan=lifespan,
    )

    application.state.job_manager = manager
    application.state.settings_loader = settings_loader
    application.state.heartbeat_seconds = heartbeat_seconds

    application.add_middleware(
        CORSMiddleware,
        allow_origins=_resolve_cors_origins(cors_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
        expose_headers=["Last-Event-ID"],
    )

    @application.exception_handler(Exception)
    async def unhandled_exception_handler(
        request: Request,
        exc: Exception,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "An unexpected internal server error occurred."},
        )

    application.include_router(router)
    return application


app = create_app()
