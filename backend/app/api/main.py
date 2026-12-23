"""FastAPI application factory and ASGI entry point for ResearchFlow AI."""

from __future__ import annotations

from contextlib import asynccontextmanager
import os
from typing import Any, Callable, Sequence

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.auth import SupabaseJWTVerifier
from app.api.manager import ResearchJobManager
from app.api.repository import (
    InMemoryResearchRepository,
    ResearchRepository,
    SupabaseResearchRepository,
)
from app.api.routes import router
from app.config import ConfigError, Settings, load_settings

DEFAULT_CORS_ORIGINS = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]


def _resolve_cors_origins(
    explicit_origins: Sequence[str] | None,
    settings_loader: Callable[[], Settings],
) -> list[str]:
    if explicit_origins is not None:
        return [origin.strip().rstrip("/") for origin in explicit_origins if origin.strip()]

    raw_env = os.getenv("CORS_ORIGINS", "").strip()
    if not raw_env:
        try:
            raw_env = settings_loader().cors_origins
        except ConfigError:
            raw_env = ""

    if raw_env:
        parsed = [origin.strip().rstrip("/") for origin in raw_env.split(",") if origin.strip()]
        if parsed:
            return parsed

    return list(DEFAULT_CORS_ORIGINS)


def _select_repository(
    explicit_repository: ResearchRepository | None,
    settings_loader: Callable[[], Settings],
) -> ResearchRepository:
    if explicit_repository is not None:
        return explicit_repository

    try:
        settings = settings_loader()
        if settings.supabase_configured:
            return SupabaseResearchRepository(settings_loader)
    except ConfigError:
        pass

    return InMemoryResearchRepository()


def create_app(
    *,
    settings_loader: Callable[[], Settings] = load_settings,
    workflow_factory: Callable[[Settings], Any] | None = None,
    resume_workflow_factory: Callable[[Settings], Any] | None = None,
    repository: ResearchRepository | None = None,
    token_verifier: SupabaseJWTVerifier | None = None,
    max_concurrent_jobs: int | None = None,
    heartbeat_seconds: float = 15.0,
    cors_origins: Sequence[str] | None = None,
) -> FastAPI:
    """Create and configure the ResearchFlow AI FastAPI application."""
    selected_repo = _select_repository(repository, settings_loader)
    resolved_max_jobs = max_concurrent_jobs
    if resolved_max_jobs is None:
        try:
            resolved_max_jobs = settings_loader().max_concurrent_jobs
        except ConfigError:
            resolved_max_jobs = 3
    manager = ResearchJobManager(
        settings_loader=settings_loader,
        workflow_factory=workflow_factory,
        resume_workflow_factory=resume_workflow_factory,
        repository=selected_repo,
        max_concurrent_jobs=resolved_max_jobs,
    )
    verifier = token_verifier or SupabaseJWTVerifier(settings_loader)

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI):
        app_instance.state.job_manager.recover_interrupted_jobs()
        yield
        app_instance.state.job_manager.shutdown()

    application = FastAPI(
        title="ResearchFlow AI API",
        version="4.0.0",
        description="Authenticated multi-user API for the three-agent LangGraph research platform.",
        lifespan=lifespan,
    )

    application.state.job_manager = manager
    application.state.settings_loader = settings_loader
    application.state.token_verifier = verifier
    application.state.heartbeat_seconds = heartbeat_seconds

    application.add_middleware(
        CORSMiddleware,
        allow_origins=_resolve_cors_origins(cors_origins, settings_loader),
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Last-Event-ID"],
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
