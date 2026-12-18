"""FastAPI routes for health, job lifecycle, SSE streaming, and results."""

from __future__ import annotations

import asyncio
from typing import AsyncIterator

from fastapi import APIRouter, Header, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse

from app.api.manager import (
    ConcurrencyLimitError,
    JobNotCompletedError,
    JobNotFoundError,
    ResearchJobManager,
)
from app.api.schemas import (
    ErrorResponse,
    HealthResponse,
    ResearchCreateRequest,
    ResearchCreateResponse,
    ResearchEvent,
    ResearchResultResponse,
    ResearchStatusResponse,
)
from app.config import ConfigError, DEFAULT_LLM_MODEL, load_settings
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


@router.get(
    "/health",
    response_model=HealthResponse,
)
def health_check(request: Request) -> HealthResponse:
    """Return service health and configuration readiness without leaking secrets."""
    manager = _get_manager(request)
    settings_loader = request.app.state.settings_loader
    model_name = DEFAULT_LLM_MODEL
    config_ready = False
    try:
        settings = settings_loader()
        model_name = settings.llm_model
        config_ready = True
    except ConfigError:
        config_ready = False

    return HealthResponse(
        status="ok",
        service="ResearchFlow AI",
        model=model_name,
        config_ready=config_ready,
        active_jobs=manager.active_job_count(),
    )


@router.post(
    "/research",
    response_model=ResearchCreateResponse,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def start_research(
    payload: ResearchCreateRequest,
    request: Request,
) -> ResearchCreateResponse:
    """Validate a topic and start an isolated background research job."""
    manager = _get_manager(request)
    try:
        job = manager.start_job(payload.topic)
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
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    return ResearchCreateResponse(
        research_id=job.research_id,
        topic=job.topic,
        status=job.status,
        created_at=job.created_at,
        max_revisions=int(job.state.get("max_revisions", DEFAULT_MAX_REVISIONS)),
    )


@router.get(
    "/research/{research_id}/status",
    response_model=ResearchStatusResponse,
    responses={404: {"model": ErrorResponse}},
)
def get_research_status(research_id: str, request: Request) -> ResearchStatusResponse:
    """Return current progress and agent states for a research job."""
    manager = _get_manager(request)
    try:
        return manager.get_status(research_id)
    except JobNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Research job '{research_id}' not found.",
        ) from exc


@router.post(
    "/research/{research_id}/cancel",
    response_model=ResearchStatusResponse,
    responses={404: {"model": ErrorResponse}},
)
def cancel_research(research_id: str, request: Request) -> ResearchStatusResponse:
    """Request cancellation for an active research job."""
    manager = _get_manager(request)
    try:
        return manager.cancel_job(research_id)
    except JobNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Research job '{research_id}' not found.",
        ) from exc


@router.get(
    "/research/{research_id}/result",
    response_model=ResearchResultResponse,
    responses={
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
)
def get_research_result(research_id: str, request: Request) -> ResearchResultResponse:
    """Return the final report, sources, and review details for a completed job."""
    manager = _get_manager(request)
    try:
        return manager.get_result(research_id)
    except JobNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Research job '{research_id}' not found.",
        ) from exc
    except JobNotCompletedError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


@router.get(
    "/research/{research_id}/stream",
    responses={404: {"model": ErrorResponse}},
)
async def stream_research_events(
    research_id: str,
    request: Request,
    last_event_id_query: int | None = Query(default=None, alias="last_event_id", ge=0),
    last_event_id_header: str | None = Header(default=None, alias="Last-Event-ID"),
) -> StreamingResponse:
    """Stream live LangGraph agent events over Server-Sent Events with replay support."""
    manager = _get_manager(request)
    heartbeat_seconds: float = request.app.state.heartbeat_seconds
    effective_last_id = _parse_last_event_id(last_event_id_header, last_event_id_query)

    try:
        replay_events, is_terminal, queue = manager.subscribe(
            research_id,
            last_event_id=effective_last_id,
        )
    except JobNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Research job '{research_id}' not found.",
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
