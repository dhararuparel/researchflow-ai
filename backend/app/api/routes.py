"""Authenticated FastAPI routes for research lifecycle, history, profiles, and SSE."""

from __future__ import annotations

import asyncio
from typing import AsyncIterator

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse

from app.api.auth import AuthenticatedUser, get_current_user
from app.api.manager import (
    ConcurrencyLimitError,
    JobInProgressError,
    JobNotCompletedError,
    JobNotFoundError,
    NotRecoverableError,
    ResearchJobManager,
)
from app.api.repository import PersistenceError
from app.api.schemas import (
    DeleteResearchResponse,
    ErrorResponse,
    HealthResponse,
    ProfileResponse,
    ProfileUpdateRequest,
    ResearchCreateRequest,
    ResearchCreateResponse,
    ResearchEvent,
    ResearchHistoryResponse,
    ResearchJobStatus,
    ResearchResultResponse,
    ResearchSessionDetailResponse,
    ResearchStatusResponse,
)
from app.config import ConfigError, DEFAULT_LLM_MODEL
from app.graph.workflow import DEFAULT_MAX_REVISIONS

router = APIRouter(prefix="/api", tags=["research"])


def _get_manager(request: Request) -> ResearchJobManager:
    return request.app.state.job_manager


def _format_sse(event: ResearchEvent) -> str:
    payload = event.model_dump_json()
    return f"id: {event.id}\nevent: {event.event_type}\ndata: {payload}\n\n"


def _parse_last_event_id(
    header_value: str | None,
    query_value: int | None,
) -> int:
    if query_value is not None:
        return max(0, query_value)
    if header_value is None:
        return 0
    try:
        return max(0, int(header_value.strip()))
    except ValueError:
        return 0


@router.get("/health", response_model=HealthResponse)
def health_check(request: Request) -> HealthResponse:
    """Public health check returning configuration readiness without exposing secrets."""
    manager = _get_manager(request)
    settings_loader = request.app.state.settings_loader
    model_name = DEFAULT_LLM_MODEL
    config_ready = False
    auth_configured = False
    supabase_configured = False

    try:
        settings = settings_loader()
        model_name = settings.llm_model
        config_ready = True
        auth_configured = settings.auth_configured
        supabase_configured = settings.supabase_configured
    except ConfigError:
        config_ready = False

    return HealthResponse(
        status="ok",
        service="ResearchFlow AI",
        model=model_name,
        config_ready=config_ready,
        auth_configured=auth_configured,
        supabase_configured=supabase_configured,
        active_jobs=manager.active_job_count(),
    )


@router.get(
    "/profile",
    response_model=ProfileResponse,
    responses={401: {"model": ErrorResponse}},
)
def get_profile(
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> ProfileResponse:
    """Return the authenticated user's profile."""
    manager = _get_manager(request)
    try:
        profile = manager.get_profile(current_user)
    except PersistenceError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    return ProfileResponse(
        id=profile.id,
        email=current_user.email,
        display_name=profile.display_name,
        created_at=profile.created_at,
        updated_at=profile.updated_at,
    )


@router.patch(
    "/profile",
    response_model=ProfileResponse,
    responses={401: {"model": ErrorResponse}},
)
def update_profile(
    payload: ProfileUpdateRequest,
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> ProfileResponse:
    """Update the authenticated user's display name."""
    manager = _get_manager(request)
    try:
        profile = manager.update_profile(current_user, payload.display_name)
    except PersistenceError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    return ProfileResponse(
        id=profile.id,
        email=current_user.email,
        display_name=profile.display_name,
        created_at=profile.created_at,
        updated_at=profile.updated_at,
    )


@router.post(
    "/research",
    response_model=ResearchCreateResponse,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        401: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def start_research(
    payload: ResearchCreateRequest,
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> ResearchCreateResponse:
    """Validate a topic and start an isolated research job for the authenticated user."""
    manager = _get_manager(request)
    try:
        job = manager.start_job(payload.topic, current_user)
    except ConfigError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except ConcurrencyLimitError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
        ) from exc
    except PersistenceError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    return ResearchCreateResponse(
        research_id=job.research_id,
        topic=job.topic,
        status=job.status,
        stage=job.stage,
        retry_count=job.retry_count,
        created_at=job.created_at,
        max_revisions=int(job.state.get("max_revisions", DEFAULT_MAX_REVISIONS)),
    )


@router.post(
    "/research/{research_id}/retry",
    response_model=ResearchCreateResponse,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def retry_research_generation(
    research_id: str,
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> ResearchCreateResponse:
    """Resume report generation from saved evidence without calling Tavily again."""
    manager = _get_manager(request)
    try:
        job = manager.retry_generation(research_id, current_user)
    except JobNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Research session not found.",
        ) from exc
    except (JobInProgressError, NotRecoverableError) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except ConcurrencyLimitError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
        ) from exc
    except (ConfigError, PersistenceError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    return ResearchCreateResponse(
        research_id=job.research_id,
        topic=job.topic,
        status=job.status,
        stage=job.stage,
        retry_count=job.retry_count,
        created_at=job.created_at,
        max_revisions=int(job.state.get("max_revisions", DEFAULT_MAX_REVISIONS)),
    )


@router.get(
    "/research",
    response_model=ResearchHistoryResponse,
    responses={401: {"model": ErrorResponse}},
)
def list_research_sessions(
    request: Request,
    q: str = Query(default="", max_length=200),
    status_filter: ResearchJobStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> ResearchHistoryResponse:
    """List persistent research sessions belonging to the authenticated user."""
    manager = _get_manager(request)
    try:
        return manager.list_sessions(
            current_user,
            q=q,
            status_filter=status_filter,
            limit=limit,
            offset=offset,
        )
    except PersistenceError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc


@router.get(
    "/research/{research_id}",
    response_model=ResearchSessionDetailResponse,
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def get_research_detail(
    research_id: str,
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> ResearchSessionDetailResponse:
    """Return session metadata and persisted result (if completed) for the owner."""
    manager = _get_manager(request)
    try:
        return manager.get_session_detail(research_id, current_user)
    except JobNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Research session not found.",
        ) from exc
    except PersistenceError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc


@router.get(
    "/research/{research_id}/status",
    response_model=ResearchStatusResponse,
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def get_research_status(
    research_id: str,
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> ResearchStatusResponse:
    """Return current progress and agent states for an owned research session."""
    manager = _get_manager(request)
    try:
        return manager.get_status(research_id, current_user)
    except JobNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Research session not found.",
        ) from exc
    except PersistenceError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc


@router.post(
    "/research/{research_id}/cancel",
    response_model=ResearchStatusResponse,
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def cancel_research(
    research_id: str,
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> ResearchStatusResponse:
    """Request cancellation for an owned active research session."""
    manager = _get_manager(request)
    try:
        return manager.cancel_job(research_id, current_user)
    except JobNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Research session not found.",
        ) from exc


@router.get(
    "/research/{research_id}/result",
    response_model=ResearchResultResponse,
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
)
def get_research_result(
    research_id: str,
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> ResearchResultResponse:
    """Return the final report, sources, and review details for a completed session."""
    manager = _get_manager(request)
    try:
        return manager.get_result(research_id, current_user)
    except JobNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Research session not found.",
        ) from exc
    except JobNotCompletedError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except PersistenceError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc


@router.delete(
    "/research/{research_id}",
    response_model=DeleteResearchResponse,
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
)
def delete_research_session(
    research_id: str,
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> DeleteResearchResponse:
    """Delete an owned research session and cascade its results and events."""
    manager = _get_manager(request)
    try:
        manager.delete_session(research_id, current_user)
        return DeleteResearchResponse(deleted=True, research_id=research_id)
    except JobNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Research session not found.",
        ) from exc
    except JobInProgressError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except PersistenceError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc


@router.get(
    "/research/{research_id}/stream",
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
async def stream_research_events(
    research_id: str,
    request: Request,
    last_event_id_query: int | None = Query(default=None, alias="last_event_id", ge=0),
    last_event_id_header: str | None = Header(default=None, alias="Last-Event-ID"),
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> StreamingResponse:
    """Stream live or persisted LangGraph progress events over authenticated SSE."""
    manager = _get_manager(request)
    heartbeat_seconds: float = request.app.state.heartbeat_seconds
    effective_last_id = _parse_last_event_id(last_event_id_header, last_event_id_query)

    try:
        replay_events, is_terminal, queue = manager.subscribe(
            research_id,
            current_user,
            last_event_id=effective_last_id,
        )
    except JobNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Research session not found.",
        ) from exc
    except PersistenceError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    async def event_generator() -> AsyncIterator[str]:
        try:
            for event in replay_events:
                if await request.is_disconnected():
                    return
                yield _format_sse(event)

            if is_terminal or queue is None:
                return

            while True:
                if await request.is_disconnected():
                    return
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=heartbeat_seconds)
                except asyncio.TimeoutError:
                    yield ": heartbeat\n\n"
                    continue

                if event is None:
                    return
                yield _format_sse(event)
        finally:
            manager.unsubscribe(research_id, queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
