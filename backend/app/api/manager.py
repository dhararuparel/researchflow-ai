"""Thread-safe, user-isolated job manager with evidence recovery and persistent storage."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
import logging
import threading
from typing import Any, Callable
from uuid import uuid4

from app.agents import AgentExecutionError
from app.api.auth import AuthenticatedUser
from app.api.repository import (
    DEFAULT_MAX_GENERATION_RETRIES,
    INTERRUPTED_ERROR_MESSAGE,
    InMemoryResearchRepository,
    PersistedEvent,
    PersistedProfile,
    PersistedResult,
    PersistedSession,
    ResearchRepository,
    is_session_recoverable,
)
from app.api.schemas import (
    AgentPhaseStatus,
    ResearchEvent,
    ResearchHistoryResponse,
    ResearchJobStatus,
    ResearchResultResponse,
    ResearchSessionDetailResponse,
    ResearchSessionSummary,
    ResearchStage,
    ResearchStatusResponse,
)
from app.config import ConfigError, Settings, load_settings, redact_secrets
from app.graph.state import AgentState
from app.graph.workflow import (
    DEFAULT_MAX_REVISIONS,
    build_resume_workflow,
    build_workflow,
    create_initial_state,
)
from app.tools import TavilySearchError

logger = logging.getLogger(__name__)

TERMINAL_STATUSES: set[str] = {"completed", "failed", "cancelled", "interrupted"}


class JobNotFoundError(KeyError):
    """Raised when a requested research_id does not exist or belongs to another user."""


class JobNotCompletedError(RuntimeError):
    """Raised when requesting final results for a non-completed job."""


class JobInProgressError(RuntimeError):
    """Raised when an operation conflicts with an actively running job."""


class NotRecoverableError(RuntimeError):
    """Raised when a session cannot resume generation (missing evidence or already approved)."""


class ConcurrencyLimitError(RuntimeError):
    """Raised when too many research jobs are active simultaneously."""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _persisted_event_to_schema(ev: PersistedEvent) -> ResearchEvent:
    data = ev.event_data or {}
    return ResearchEvent(
        id=ev.sequence_number,
        research_id=ev.research_id,
        event_type=ev.event_type,
        timestamp=ev.created_at,
        status=data.get("status", "running"),
        stage=data.get("stage", "RESEARCHING"),
        message=str(data.get("message") or ""),
        metadata=dict(data.get("metadata") or {}),
    )


def _persisted_result_to_schema(
    session: PersistedSession,
    result: PersistedResult,
) -> ResearchResultResponse:
    return ResearchResultResponse(
        research_id=session.id,
        topic=session.topic,
        status=session.status,  # type: ignore[arg-type]
        stage=session.stage,  # type: ignore[arg-type]
        sources=result.sources,  # type: ignore[arg-type]
        report=result.report_markdown,
        review=result.review_feedback,
        approved=result.final_status == "APPROVED",
        final_status=result.final_status,
        revision_count=result.revision_count,
        max_revisions=DEFAULT_MAX_REVISIONS,
        retry_count=session.retry_count,
        latest_score=result.review_score,
        review_history=result.review_history,  # type: ignore[arg-type]
        source_validation=result.source_validation or None,  # type: ignore[arg-type]
        created_at=session.created_at,
        completed_at=session.completed_at,
    )


@dataclass
class _Subscriber:
    loop: asyncio.AbstractEventLoop
    queue: asyncio.Queue[ResearchEvent | None]


@dataclass
class ResearchJob:
    """Isolated per-request execution record for a single research topic."""

    research_id: str
    user: AuthenticatedUser
    topic: str
    state: AgentState
    created_at: str
    updated_at: str
    status: ResearchJobStatus = "queued"
    stage: ResearchStage = "QUEUED"
    current_agent: str | None = None
    agent_states: dict[str, AgentPhaseStatus] = field(
        default_factory=lambda: {
            "researcher": "pending",
            "writer": "pending",
            "reviewer": "pending",
        }
    )
    evidence_saved: bool = False
    retry_count: int = 0
    error: str | None = None
    completed_at: str | None = None
    events: list[ResearchEvent] = field(default_factory=list)
    next_event_seq: int = 1
    subscribers: list[_Subscriber] = field(default_factory=list)
    cancel_event: threading.Event = field(default_factory=threading.Event)


DEFAULT_MAX_RETAINED_TERMINAL_JOBS = 50


class ResearchJobManager:
    """Manages isolated workflow execution, generation recovery, SSE, and persistence."""

    def __init__(
        self,
        *,
        settings_loader: Callable[[], Settings] = load_settings,
        workflow_factory: Callable[[Settings], Any] | None = None,
        resume_workflow_factory: Callable[[Settings], Any] | None = None,
        repository: ResearchRepository | None = None,
        max_concurrent_jobs: int = 3,
        max_retained_jobs: int = DEFAULT_MAX_RETAINED_TERMINAL_JOBS,
    ) -> None:
        self._settings_loader = settings_loader
        self._workflow_factory = workflow_factory or (lambda s: build_workflow(s))
        self._resume_workflow_factory = resume_workflow_factory or (
            lambda s: build_resume_workflow(s)
        )
        self._repository: ResearchRepository = repository or InMemoryResearchRepository()
        self._max_concurrent_jobs = max(1, int(max_concurrent_jobs))
        self._max_retained_jobs = max(0, int(max_retained_jobs))
        self._started_at: datetime = datetime.now(timezone.utc)
        self._lock = threading.RLock()
        self._jobs: dict[str, ResearchJob] = {}
        self._executor = ThreadPoolExecutor(
            max_workers=self._max_concurrent_jobs,
            thread_name_prefix="researchflow-worker",
        )

    @property
    def repository(self) -> ResearchRepository:
        return self._repository

    def recover_interrupted_jobs(self) -> int:
        """Mark any leftover queued/running sessions from a prior crash as interrupted."""
        recovered = self._repository.recover_interrupted_jobs()
        if recovered:
            logger.warning(
                "Marked %d interrupted research session(s) from prior run.",
                recovered,
            )
        return recovered

    def active_job_count(self) -> int:
        """Return the number of currently queued or running jobs."""
        with self._lock:
            return sum(1 for job in self._jobs.values() if job.status in {"queued", "running"})

    @staticmethod
    def _parse_iso_utc(value: str | None) -> datetime | None:
        if not value:
            return None
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    def _reconcile_orphaned_session(
        self,
        user: AuthenticatedUser,
        session: PersistedSession,
    ) -> PersistedSession:
        """Mark a prior-process queued/running session as interrupted when absent from memory."""
        if session.status not in {"queued", "running"}:
            return session
        with self._lock:
            if session.id in self._jobs:
                return session
        ts = self._parse_iso_utc(session.updated_at or session.created_at)
        if ts is None or ts >= self._started_at:
            return session
        completed_at = _utc_now_iso()
        try:
            updated = self._repository.update_session(
                user,
                session.id,
                {
                    "status": "interrupted",
                    "stage": "INTERRUPTED",
                    "error_message": INTERRUPTED_ERROR_MESSAGE,
                    "completed_at": completed_at,
                },
            )
            if updated is not None:
                logger.warning(
                    "Reconciled orphaned %s session %s to interrupted.",
                    session.status,
                    session.id,
                )
                return updated
        except Exception as exc:
            logger.warning("Failed to reconcile orphaned session %s: %s", session.id, exc)
        return session

    def start_job(self, topic: str, user: AuthenticatedUser) -> ResearchJob:
        """Validate configuration, persist session, and enqueue isolated execution."""
        cleaned_topic = topic.strip()
        if len(cleaned_topic) < 3:
            raise ValueError("Research topic must be at least 3 characters.")

        settings = self._settings_loader()

        with self._lock:
            active_count = sum(
                1 for job in self._jobs.values() if job.status in {"queued", "running"}
            )
            if active_count >= self._max_concurrent_jobs:
                raise ConcurrencyLimitError(
                    f"Maximum of {self._max_concurrent_jobs} concurrent research jobs reached. "
                    "Please wait for an active job to finish."
                )

            research_id = str(uuid4())
            now = _utc_now_iso()
            self._repository.create_session(
                user=user,
                research_id=research_id,
                topic=cleaned_topic,
                status="queued",
                created_at=now,
                stage="QUEUED",
            )

            job = ResearchJob(
                research_id=research_id,
                user=user,
                topic=cleaned_topic,
                state=create_initial_state(cleaned_topic),
                created_at=now,
                updated_at=now,
                status="queued",
                stage="QUEUED",
            )
            self._jobs[research_id] = job

        try:
            self._executor.submit(self._execute_job, research_id, settings, False)
        except Exception as exc:
            safe_error = redact_secrets(str(exc), settings.secret_values())
            self._handle_failure(
                research_id,
                f"Failed to schedule research job: {safe_error or exc.__class__.__name__}",
            )
            raise
        return job

    def retry_generation(self, research_id: str, user: AuthenticatedUser) -> ResearchJob:
        """Resume generation from saved Tavily evidence without re-running Researcher."""
        settings = self._settings_loader()

        with self._lock:
            existing_active = self._jobs.get(research_id)
            if existing_active is not None:
                if existing_active.user.user_id != user.user_id:
                    raise JobNotFoundError(research_id)
                if existing_active.status in {"queued", "running"}:
                    raise JobInProgressError(
                        "A research or retry job is already running for this session."
                    )

            session = self._repository.get_session(user, research_id)
            if session is None:
                raise JobNotFoundError(research_id)

            if session.status in {"queued", "running"}:
                raise JobInProgressError(
                    "A research or retry job is already running for this session."
                )

            if session.retry_count >= DEFAULT_MAX_GENERATION_RETRIES and (
                session.evidence_saved and session.saved_sources
            ):
                raise NotRecoverableError(
                    f"Maximum generation retry limit ({DEFAULT_MAX_GENERATION_RETRIES}) reached for this session. "
                    "Please start a new research run."
                )

            if not is_session_recoverable(
                status=session.status,
                stage=session.stage,
                final_status=session.final_status,
                evidence_saved=session.evidence_saved,
                saved_sources=session.saved_sources,
                retry_count=session.retry_count,
            ):
                raise NotRecoverableError(
                    "This session cannot resume generation because no saved research evidence is available or it is already approved."
                )

            active_count = sum(
                1 for job in self._jobs.values() if job.status in {"queued", "running"}
            )
            if active_count >= self._max_concurrent_jobs:
                raise ConcurrencyLimitError(
                    f"Maximum of {self._max_concurrent_jobs} concurrent research jobs reached. "
                    "Please wait for an active job to finish."
                )

            prior_events = [
                _persisted_event_to_schema(ev)
                for ev in self._repository.list_events(user, research_id)
            ]
            prior_result = self._repository.get_result(user, research_id)
            prior_history = list(prior_result.review_history) if prior_result else []

            next_retry = session.retry_count + 1
            next_seq = (prior_events[-1].id + 1) if prior_events else 1

            resumed_state = create_initial_state(session.topic)
            resumed_state["sources"] = list(session.saved_sources)
            resumed_state["review_history"] = prior_history

            now = _utc_now_iso()
            self._repository.update_session(
                user,
                research_id,
                {
                    "status": "running",
                    "stage": "GENERATING",
                    "retry_count": next_retry,
                    "error_message": None,
                    "completed_at": None,
                },
            )

            job = ResearchJob(
                research_id=research_id,
                user=user,
                topic=session.topic,
                state=resumed_state,
                created_at=session.created_at,
                updated_at=now,
                status="running",
                stage="GENERATING",
                current_agent="writer",
                agent_states={
                    "researcher": "completed",
                    "writer": "running",
                    "reviewer": "pending",
                },
                evidence_saved=True,
                retry_count=next_retry,
                events=prior_events,
                next_event_seq=next_seq,
            )
            self._jobs[research_id] = job

        try:
            self._executor.submit(self._execute_job, research_id, settings, True)
        except Exception as exc:
            safe_error = redact_secrets(str(exc), settings.secret_values())
            self._handle_failure(
                research_id,
                f"Failed to schedule retry job: {safe_error or exc.__class__.__name__}",
            )
            raise
        return job

    def cancel_job(self, research_id: str, user: AuthenticatedUser) -> ResearchStatusResponse:
        """Request cancellation for an active research job owned by user."""
        with self._lock:
            job = self._jobs.get(research_id)
            if job is not None:
                if job.user.user_id != user.user_id:
                    raise JobNotFoundError(research_id)
                if job.status in TERMINAL_STATUSES:
                    return self._build_status_locked(job)
                job.cancel_event.set()
                if job.status == "queued":
                    self._mark_cancelled_locked(job)
                return self._build_status_locked(job)

        session = self._repository.get_session(user, research_id)
        if session is None:
            raise JobNotFoundError(research_id)
        session = self._reconcile_orphaned_session(user, session)
        return self._status_from_persisted(user, session)

    def get_status(self, research_id: str, user: AuthenticatedUser) -> ResearchStatusResponse:
        """Return current progress snapshot (memory if active, repository if persisted)."""
        with self._lock:
            job = self._jobs.get(research_id)
            if job is not None:
                if job.user.user_id != user.user_id:
                    raise JobNotFoundError(research_id)
                return self._build_status_locked(job)

        session = self._repository.get_session(user, research_id)
        if session is None:
            raise JobNotFoundError(research_id)
        session = self._reconcile_orphaned_session(user, session)
        return self._status_from_persisted(user, session)

    def get_result(self, research_id: str, user: AuthenticatedUser) -> ResearchResultResponse:
        """Return final research result for a completed session owned by user."""
        with self._lock:
            job = self._jobs.get(research_id)
            if job is not None:
                if job.user.user_id != user.user_id:
                    raise JobNotFoundError(research_id)
                if job.status in {"queued", "running"}:
                    raise JobNotCompletedError("Research job is still in progress.")
                if job.status == "failed":
                    raise JobNotCompletedError(job.error or "Research job failed.")
                if job.status == "cancelled":
                    raise JobNotCompletedError("Research job was cancelled.")
                if job.status == "interrupted":
                    raise JobNotCompletedError(job.error or "Research job was interrupted.")

                state = job.state
                history = list(state.get("review_history") or [])
                latest_score = history[-1].get("score") if history else None
                source_validation = state.get("source_validation") or None

                return ResearchResultResponse(
                    research_id=job.research_id,
                    topic=job.topic,
                    status=job.status,
                    stage=job.stage,
                    sources=list(state.get("sources") or []),
                    report=state.get("report", ""),
                    review=state.get("review", ""),
                    approved=bool(state.get("approved")),
                    final_status=state.get("final_status")
                    or ("APPROVED" if state.get("approved") else "NEEDS_REVISION"),
                    revision_count=int(state.get("revision_count") or 0),
                    max_revisions=int(state.get("max_revisions", DEFAULT_MAX_REVISIONS)),
                    retry_count=job.retry_count,
                    latest_score=latest_score,
                    review_history=history,
                    source_validation=source_validation,
                    created_at=job.created_at,
                    completed_at=job.completed_at,
                )

        session = self._repository.get_session(user, research_id)
        if session is None:
            raise JobNotFoundError(research_id)
        if session.status in {"queued", "running"}:
            raise JobNotCompletedError("Research job is still in progress.")
        if session.status in {"failed", "cancelled", "interrupted"}:
            raise JobNotCompletedError(
                session.error_message or f"Research job {session.status}."
            )

        result = self._repository.get_result(user, research_id)
        if result is None:
            raise JobNotCompletedError("Research result is not available.")
        return _persisted_result_to_schema(session, result)

    def list_sessions(
        self,
        user: AuthenticatedUser,
        *,
        q: str = "",
        status_filter: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> ResearchHistoryResponse:
        """List persisted research sessions owned by user."""
        rows, total = self._repository.list_sessions(
            user,
            q=q,
            status_filter=status_filter,
            limit=limit,
            offset=offset,
        )
        reconciled_rows: list[dict[str, Any]] = []
        for row in rows:
            if row.get("status") in {"queued", "running"}:
                rid = str(row.get("research_id", ""))
                with self._lock:
                    in_memory = rid in self._jobs
                if not in_memory:
                    ts = self._parse_iso_utc(row.get("updated_at") or row.get("created_at"))
                    if ts is not None and ts < self._started_at:
                        session = self._repository.get_session(user, rid)
                        if session is not None:
                            updated = self._reconcile_orphaned_session(user, session)
                            if updated.status != row.get("status"):
                                row = {
                                    **row,
                                    "status": updated.status,
                                    "stage": updated.stage,
                                    "error_message": updated.error_message,
                                    "completed_at": updated.completed_at,
                                    "updated_at": updated.updated_at,
                                    "recoverable": is_session_recoverable(
                                        status=updated.status,
                                        stage=updated.stage,
                                        final_status=updated.final_status,
                                        evidence_saved=updated.evidence_saved,
                                        saved_sources=updated.saved_sources,
                                        retry_count=updated.retry_count,
                                    ),
                                }
            reconciled_rows.append(row)
        return ResearchHistoryResponse(
            items=[ResearchSessionSummary(**row) for row in reconciled_rows],
            total=total,
            limit=limit,
            offset=offset,
        )

    def get_session_detail(
        self,
        research_id: str,
        user: AuthenticatedUser,
    ) -> ResearchSessionDetailResponse:
        """Return session metadata and completed result (if available) for user."""
        session = self._repository.get_session(user, research_id)
        if session is None:
            raise JobNotFoundError(research_id)
        session = self._reconcile_orphaned_session(user, session)

        persisted_result = (
            self._repository.get_result(user, research_id)
            if session.status == "completed"
            else None
        )
        events = self._repository.list_events(user, research_id)
        recoverable = is_session_recoverable(
            status=session.status,
            stage=session.stage,
            final_status=session.final_status,
            evidence_saved=session.evidence_saved,
            saved_sources=session.saved_sources,
            retry_count=session.retry_count,
        )
        summary = ResearchSessionSummary(
            research_id=session.id,
            topic=session.topic,
            status=session.status,  # type: ignore[arg-type]
            stage=session.stage,  # type: ignore[arg-type]
            final_status=session.final_status,
            review_score=persisted_result.review_score if persisted_result else None,
            revision_count=persisted_result.revision_count if persisted_result else 0,
            retry_count=session.retry_count,
            evidence_saved=session.evidence_saved,
            recoverable=recoverable,
            created_at=session.created_at,
            started_at=session.started_at,
            completed_at=session.completed_at,
            updated_at=session.updated_at,
            error_message=session.error_message,
        )
        return ResearchSessionDetailResponse(
            session=summary,
            result=(
                _persisted_result_to_schema(session, persisted_result)
                if persisted_result
                else None
            ),
            events_count=len(events),
        )

    def delete_session(self, research_id: str, user: AuthenticatedUser) -> bool:
        """Delete an owned research session and cascade its results and events."""
        with self._lock:
            job = self._jobs.get(research_id)
            if job is not None:
                if job.user.user_id != user.user_id:
                    raise JobNotFoundError(research_id)
                if job.status in {"queued", "running"}:
                    raise JobInProgressError(
                        "Cancel the active research job before deleting it."
                    )

        deleted = self._repository.delete_session(user, research_id)
        if not deleted:
            raise JobNotFoundError(research_id)

        with self._lock:
            self._jobs.pop(research_id, None)
        return True

    def get_profile(self, user: AuthenticatedUser) -> PersistedProfile:
        return self._repository.get_profile(user)

    def update_profile(
        self,
        user: AuthenticatedUser,
        display_name: str,
    ) -> PersistedProfile:
        return self._repository.update_profile(user, display_name)

    def subscribe(
        self,
        research_id: str,
        user: AuthenticatedUser,
        *,
        last_event_id: int = 0,
    ) -> tuple[list[ResearchEvent], bool, asyncio.Queue[ResearchEvent | None] | None]:
        """Fetch missed events and register live queue for an owned research session."""
        loop = asyncio.get_running_loop()
        with self._lock:
            job = self._jobs.get(research_id)
            if job is not None:
                if job.user.user_id != user.user_id:
                    raise JobNotFoundError(research_id)
                replay = [event for event in job.events if event.id > last_event_id]
                if job.status in TERMINAL_STATUSES:
                    return replay, True, None

                queue: asyncio.Queue[ResearchEvent | None] = asyncio.Queue()
                job.subscribers.append(_Subscriber(loop=loop, queue=queue))
                return replay, False, queue

        session = self._repository.get_session(user, research_id)
        if session is None:
            raise JobNotFoundError(research_id)
        session = self._reconcile_orphaned_session(user, session)

        persisted_events = self._repository.list_events(
            user,
            research_id,
            after_sequence=last_event_id,
        )
        replay = [_persisted_event_to_schema(ev) for ev in persisted_events]
        return replay, True, None

    def unsubscribe(
        self,
        research_id: str,
        queue: asyncio.Queue[ResearchEvent | None] | None,
    ) -> None:
        if queue is None:
            return
        with self._lock:
            job = self._jobs.get(research_id)
            if job is None:
                return
            job.subscribers = [sub for sub in job.subscribers if sub.queue is not queue]

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)

    def _status_from_persisted(
        self,
        user: AuthenticatedUser,
        session: PersistedSession,
    ) -> ResearchStatusResponse:
        events = self._repository.list_events(user, session.id)
        result = (
            self._repository.get_result(user, session.id)
            if session.status == "completed"
            else None
        )
        agent_states: dict[str, AgentPhaseStatus] = {
            "researcher": "completed" if session.evidence_saved else "pending",
            "writer": "pending",
            "reviewer": "pending",
        }
        source_count = (
            len(result.sources)
            if result
            else len(session.saved_sources)
        )
        revision_count = result.revision_count if result else 0
        latest_score = result.review_score if result else None
        latest_decision = result.final_status if result else session.final_status
        current_agent: str | None = None

        for ev in events:
            meta = ev.event_data.get("metadata") or {}
            if ev.event_type == "researcher_started":
                agent_states["researcher"] = "running"
                current_agent = "researcher"
            elif ev.event_type == "researcher_completed":
                agent_states["researcher"] = "completed"
                if isinstance(meta.get("source_count"), int):
                    source_count = meta["source_count"]
            elif ev.event_type in {"writer_started", "retry_started"}:
                agent_states["writer"] = "running"
                agent_states["reviewer"] = "pending"
                current_agent = "writer"
            elif ev.event_type == "writer_completed":
                agent_states["writer"] = "completed"
                if isinstance(meta.get("revision_count"), int):
                    revision_count = meta["revision_count"]
            elif ev.event_type == "reviewer_started":
                agent_states["reviewer"] = "running"
                current_agent = "reviewer"
            elif ev.event_type == "reviewer_completed":
                if meta.get("decision") == "REVIEW_FAILED":
                    agent_states["reviewer"] = "failed"
                else:
                    agent_states["reviewer"] = "completed"
                if meta.get("score") is not None:
                    latest_score = meta["score"]
                if isinstance(meta.get("decision"), str):
                    latest_decision = meta["decision"]
            elif ev.event_type == "research_completed":
                current_agent = None
            elif ev.event_type == "research_failed":
                failed_agent = meta.get("failed_agent")
                if isinstance(failed_agent, str) and failed_agent in agent_states:
                    agent_states[failed_agent] = "failed"
                current_agent = None

        if session.status in TERMINAL_STATUSES:
            current_agent = None

        recoverable = is_session_recoverable(
            status=session.status,
            stage=session.stage,
            final_status=session.final_status,
            evidence_saved=session.evidence_saved,
            saved_sources=session.saved_sources,
            retry_count=session.retry_count,
        )

        return ResearchStatusResponse(
            research_id=session.id,
            topic=session.topic,
            status=session.status,  # type: ignore[arg-type]
            stage=session.stage,  # type: ignore[arg-type]
            current_agent=current_agent,  # type: ignore[arg-type]
            agent_states=agent_states,  # type: ignore[arg-type]
            source_count=source_count,
            evidence_saved=session.evidence_saved,
            recoverable=recoverable,
            retry_count=session.retry_count,
            revision_count=revision_count,
            max_revisions=DEFAULT_MAX_REVISIONS,
            latest_score=latest_score,
            latest_decision=latest_decision,
            final_status=session.final_status,
            error=session.error_message,
            created_at=session.created_at,
            updated_at=session.updated_at,
            completed_at=session.completed_at,
            events_count=len(events),
        )

    def _build_status_locked(self, job: ResearchJob) -> ResearchStatusResponse:
        state = job.state
        history = list(state.get("review_history") or [])
        latest = history[-1] if history else {}
        saved_sources = list(state.get("sources") or [])
        final_status = state.get("final_status") or None
        recoverable = is_session_recoverable(
            status=job.status,
            stage=job.stage,
            final_status=final_status,
            evidence_saved=job.evidence_saved,
            saved_sources=saved_sources,
            retry_count=job.retry_count,
        )
        return ResearchStatusResponse(
            research_id=job.research_id,
            topic=job.topic,
            status=job.status,
            stage=job.stage,
            current_agent=job.current_agent,  # type: ignore[arg-type]
            agent_states=dict(job.agent_states),  # type: ignore[arg-type]
            source_count=len(saved_sources),
            evidence_saved=job.evidence_saved,
            recoverable=recoverable,
            retry_count=job.retry_count,
            revision_count=int(state.get("revision_count") or 0),
            max_revisions=int(state.get("max_revisions", DEFAULT_MAX_REVISIONS)),
            latest_score=latest.get("score"),
            latest_decision=latest.get("decision"),
            final_status=final_status,
            error=job.error,
            created_at=job.created_at,
            updated_at=job.updated_at,
            completed_at=job.completed_at,
            events_count=len(job.events),
        )

    def _emit_event_locked(
        self,
        job: ResearchJob,
        event_type: str,
        message: str,
        metadata: dict[str, Any] | None = None,
    ) -> ResearchEvent:
        now = _utc_now_iso()
        job.updated_at = now
        event_id = job.next_event_seq
        job.next_event_seq += 1
        event = ResearchEvent(
            id=event_id,
            research_id=job.research_id,
            event_type=event_type,
            timestamp=now,
            status=job.status,
            stage=job.stage,
            message=message,
            metadata=metadata or {},
        )
        job.events.append(event)

        try:
            self._repository.append_event(
                user=job.user,
                research_id=job.research_id,
                sequence_number=event.id,
                event_type=event.event_type,
                event_data={
                    "status": event.status,
                    "stage": event.stage,
                    "message": event.message,
                    "metadata": event.metadata,
                },
                created_at=event.timestamp,
            )
        except Exception as exc:
            logger.warning("Failed to persist research event %s: %s", event.event_type, exc)

        for sub in list(job.subscribers):
            if not sub.loop.is_closed():
                sub.loop.call_soon_threadsafe(sub.queue.put_nowait, event)
        return event

    def _prune_terminal_jobs_locked(self) -> int:
        """Evict oldest unsubscribed terminal jobs to bound memory and token retention.

        Pruned jobs remain readable from the persistent repository.
        """
        candidates = [
            job
            for job in self._jobs.values()
            if job.status in TERMINAL_STATUSES and not job.subscribers
        ]
        overflow = len(candidates) - self._max_retained_jobs
        if overflow <= 0:
            return 0
        candidates.sort(key=lambda j: (j.completed_at or j.updated_at, j.created_at))
        pruned = 0
        for job in candidates[:overflow]:
            self._jobs.pop(job.research_id, None)
            pruned += 1
        return pruned

    def _close_subscribers_locked(self, job: ResearchJob) -> None:
        for sub in list(job.subscribers):
            if not sub.loop.is_closed():
                sub.loop.call_soon_threadsafe(sub.queue.put_nowait, None)
        job.subscribers.clear()
        self._prune_terminal_jobs_locked()

    def _mark_cancelled_locked(self, job: ResearchJob) -> None:
        if job.status in TERMINAL_STATUSES:
            return
        if job.current_agent and job.agent_states.get(job.current_agent) == "running":
            job.agent_states[job.current_agent] = "failed"
        now = _utc_now_iso()
        job.status = "cancelled"
        job.stage = "CANCELLED"
        job.current_agent = None
        job.error = "Research job was cancelled."
        job.completed_at = now
        try:
            self._repository.update_session(
                job.user,
                job.research_id,
                {
                    "status": "cancelled",
                    "stage": "CANCELLED",
                    "error_message": job.error,
                    "completed_at": now,
                },
            )
        except Exception as exc:
            logger.warning("Failed to persist cancelled status: %s", exc)
        self._emit_event_locked(
            job,
            "research_failed",
            "Research workflow was cancelled.",
            {"cancelled": True},
        )
        self._close_subscribers_locked(job)

    def _execute_job(
        self,
        research_id: str,
        settings: Settings,
        is_retry: bool = False,
    ) -> None:
        """Run the full or resume LangGraph workflow for one job in a worker thread."""
        with self._lock:
            job = self._jobs.get(research_id)
            if job is None or job.cancel_event.is_set() or job.status == "cancelled":
                if job is not None and job.status != "cancelled":
                    self._mark_cancelled_locked(job)
                return

            started_at = _utc_now_iso()
            job.status = "running"

            if is_retry:
                job.stage = "GENERATING"
                job.current_agent = "writer"
                job.agent_states["researcher"] = "completed"
                job.agent_states["writer"] = "running"
                job.agent_states["reviewer"] = "pending"
                try:
                    self._repository.update_session(
                        job.user,
                        job.research_id,
                        {
                            "status": "running",
                            "stage": "GENERATING",
                            "started_at": started_at,
                            "error_message": None,
                        },
                    )
                except Exception as exc:
                    logger.warning("Failed to persist retry running status: %s", exc)

                self._emit_event_locked(
                    job,
                    "retry_started",
                    f"Resuming generation from saved research evidence (retry #{job.retry_count}).",
                    {
                        "retry_count": job.retry_count,
                        "source_count": len(job.state.get("sources") or []),
                        "evidence_saved": True,
                    },
                )
                self._emit_event_locked(
                    job,
                    "writer_started",
                    "Writer agent is generating report from saved evidence.",
                    {
                        "agent": "writer",
                        "revision_count": 0,
                        "retry_count": job.retry_count,
                        "mode": "retry_generation",
                    },
                )
            else:
                job.stage = "RESEARCHING"
                job.current_agent = "researcher"
                job.agent_states["researcher"] = "running"
                try:
                    self._repository.update_session(
                        job.user,
                        job.research_id,
                        {
                            "status": "running",
                            "stage": "RESEARCHING",
                            "started_at": started_at,
                        },
                    )
                except Exception as exc:
                    logger.warning("Failed to persist running status: %s", exc)

                self._emit_event_locked(
                    job,
                    "research_started",
                    f"Research workflow started for '{job.topic}'.",
                    {
                        "topic": job.topic,
                        "max_revisions": job.state.get("max_revisions", DEFAULT_MAX_REVISIONS),
                    },
                )
                self._emit_event_locked(
                    job,
                    "researcher_started",
                    "Researcher agent is searching web sources via Tavily.",
                    {"agent": "researcher"},
                )

            initial_state = dict(job.state)

        try:
            workflow = (
                self._resume_workflow_factory(settings)
                if is_retry
                else self._workflow_factory(settings)
            )
            for update in workflow.stream(initial_state, stream_mode="updates"):
                with self._lock:
                    if job.cancel_event.is_set():
                        self._mark_cancelled_locked(job)
                        return

                    if "researcher" in update:
                        job.state.update(update["researcher"])
                        sources = list(job.state.get("sources") or [])
                        job.evidence_saved = len(sources) > 0
                        job.stage = "EVIDENCE_SAVED"
                        job.agent_states["researcher"] = "completed"
                        try:
                            self._repository.update_session(
                                job.user,
                                job.research_id,
                                {
                                    "stage": "EVIDENCE_SAVED",
                                    "saved_sources": sources,
                                    "evidence_saved": job.evidence_saved,
                                },
                            )
                        except Exception as exc:
                            logger.warning("Failed to persist saved evidence: %s", exc)

                        self._emit_event_locked(
                            job,
                            "researcher_completed",
                            f"Retrieved and saved {len(sources)} source(s).",
                            {
                                "agent": "researcher",
                                "source_count": len(sources),
                                "evidence_saved": job.evidence_saved,
                                "sources": [
                                    {"title": s.get("title", ""), "url": s.get("url", "")}
                                    for s in sources
                                ],
                            },
                        )

                        job.stage = "GENERATING"
                        job.agent_states["writer"] = "running"
                        job.current_agent = "writer"
                        try:
                            self._repository.update_session(
                                job.user,
                                job.research_id,
                                {"stage": "GENERATING"},
                            )
                        except Exception as exc:
                            logger.warning("Failed to persist GENERATING stage: %s", exc)
                        self._emit_event_locked(
                            job,
                            "writer_started",
                            "Writer agent is generating the initial research report.",
                            {"agent": "writer", "revision_count": 0, "mode": "initial"},
                        )

                    elif "writer" in update:
                        job.state.update(update["writer"])
                        rev_count = int(job.state.get("revision_count") or 0)
                        report_text = job.state.get("report", "")
                        job.stage = "REVIEWING"
                        job.agent_states["writer"] = "completed"
                        job.agent_states["reviewer"] = "running"
                        job.current_agent = "reviewer"
                        try:
                            self._repository.update_session(
                                job.user,
                                job.research_id,
                                {"stage": "REVIEWING"},
                            )
                        except Exception as exc:
                            logger.warning("Failed to persist REVIEWING stage: %s", exc)
                        self._emit_event_locked(
                            job,
                            "writer_completed",
                            (
                                f"Writer completed revision {rev_count}."
                                if rev_count > 0
                                else "Writer completed initial report draft."
                            ),
                            {
                                "agent": "writer",
                                "revision_count": rev_count,
                                "report_chars": len(report_text),
                            },
                        )
                        self._emit_event_locked(
                            job,
                            "reviewer_started",
                            (
                                f"Reviewer agent is evaluating revision {rev_count}."
                                if rev_count > 0
                                else "Reviewer agent is evaluating the initial report."
                            ),
                            {"agent": "reviewer", "revision_count": rev_count},
                        )

                    elif "reviewer" in update:
                        job.state.update(update["reviewer"])
                        rev_count = int(job.state.get("revision_count") or 0)
                        max_revs = int(job.state.get("max_revisions", DEFAULT_MAX_REVISIONS))
                        approved = bool(job.state.get("approved"))
                        decision = job.state.get("final_status") or (
                            "APPROVED" if approved else "NEEDS_REVISION"
                        )
                        history = list(job.state.get("review_history") or [])
                        latest = history[-1] if history else {}
                        source_validation = job.state.get("source_validation") or {}

                        is_review_failed = decision == "REVIEW_FAILED"
                        job.agent_states["reviewer"] = (
                            "failed" if is_review_failed else "completed"
                        )
                        if is_review_failed:
                            job.stage = "REVIEW_FAILED"

                        event_message = (
                            "Reviewer failed after transient Gemini API retries; Writer report preserved."
                            if is_review_failed
                            else f"Reviewer decision: {decision} (Score: {latest.get('score', 'N/A')}/10)."
                        )
                        self._emit_event_locked(
                            job,
                            "reviewer_completed",
                            event_message,
                            {
                                "agent": "reviewer",
                                "revision_count": rev_count,
                                "score": latest.get("score"),
                                "decision": decision,
                                "review_failed": is_review_failed,
                                "revision_feedback": job.state.get("revision_feedback", ""),
                                "citation_coverage_percent": source_validation.get(
                                    "citation_coverage_percent"
                                ),
                                "review_history": history,
                            },
                        )

                        effective_max = max(0, min(max_revs, DEFAULT_MAX_REVISIONS))
                        if not approved and not is_review_failed and rev_count < effective_max:
                            next_rev = rev_count + 1
                            job.stage = "GENERATING"
                            job.agent_states["writer"] = "running"
                            job.current_agent = "writer"
                            try:
                                self._repository.update_session(
                                    job.user,
                                    job.research_id,
                                    {"stage": "GENERATING"},
                                )
                            except Exception as exc:
                                logger.warning("Failed to persist GENERATING stage: %s", exc)
                            self._emit_event_locked(
                                job,
                                "revision_started",
                                f"Routing feedback to Writer for revision {next_rev}/{effective_max}.",
                                {
                                    "revision_attempt": next_rev,
                                    "max_revisions": effective_max,
                                    "revision_feedback": job.state.get("revision_feedback", ""),
                                },
                            )
                            self._emit_event_locked(
                                job,
                                "writer_started",
                                f"Writer agent is revising the report (attempt {next_rev}/{effective_max}).",
                                {
                                    "agent": "writer",
                                    "revision_count": next_rev,
                                    "mode": "revision",
                                },
                            )

            with self._lock:
                if job.cancel_event.is_set():
                    self._mark_cancelled_locked(job)
                    return

                history = list(job.state.get("review_history") or [])
                latest_score = history[-1].get("score") if history else None
                final_status = job.state.get("final_status") or (
                    "APPROVED" if job.state.get("approved") else "NEEDS_REVISION"
                )
                completed_at = _utc_now_iso()
                final_stage: ResearchStage = (
                    "REVIEW_FAILED" if final_status == "REVIEW_FAILED" else "COMPLETED"
                )

                self._repository.upsert_result(
                    job.user,
                    job.research_id,
                    {
                        "sources": list(job.state.get("sources") or []),
                        "report_markdown": job.state.get("report", ""),
                        "review_score": latest_score,
                        "review_feedback": job.state.get("review", ""),
                        "source_validation": dict(job.state.get("source_validation") or {}),
                        "final_status": final_status,
                        "revision_count": int(job.state.get("revision_count") or 0),
                        "review_history": history,
                    },
                )
                session_update: dict[str, Any] = {
                    "status": "completed",
                    "stage": final_stage,
                    "final_status": final_status,
                    "completed_at": completed_at,
                }
                if final_status == "REVIEW_FAILED":
                    session_update["error_message"] = (
                        "REVIEW_FAILED: Automated LLM review unavailable after retries; report preserved."
                    )
                self._repository.update_session(
                    job.user,
                    job.research_id,
                    session_update,
                )

                job.status = "completed"
                job.stage = final_stage
                job.current_agent = None
                job.completed_at = completed_at
                self._emit_event_locked(
                    job,
                    "research_completed",
                    f"Research workflow completed with status: {final_status}.",
                    {
                        "final_status": final_status,
                        "approved": bool(job.state.get("approved")),
                        "revision_count": int(job.state.get("revision_count") or 0),
                        "retry_count": job.retry_count,
                        "latest_score": latest_score,
                        "source_count": len(job.state.get("sources") or []),
                    },
                )
                self._close_subscribers_locked(job)

        except (ConfigError, TavilySearchError, AgentExecutionError) as exc:
            safe_error = redact_secrets(str(exc), settings.secret_values())
            self._handle_failure(research_id, safe_error)
        except Exception as exc:
            safe_detail = redact_secrets(
                str(exc),
                settings.secret_values() + (job.user.access_token,),
            )
            logger.error(
                "Unexpected error during research job %s (%s): %s",
                research_id,
                exc.__class__.__name__,
                safe_detail,
            )
            self._handle_failure(
                research_id,
                f"Research workflow failed: {safe_detail or exc.__class__.__name__}",
            )

    def _handle_failure(self, research_id: str, safe_error: str) -> None:
        with self._lock:
            job = self._jobs.get(research_id)
            if job is None or job.status in TERMINAL_STATUSES:
                return
            failed_agent = job.current_agent
            if failed_agent:
                job.agent_states[failed_agent] = "failed"
            completed_at = _utc_now_iso()
            job.status = "failed"
            job.stage = "FAILED"
            job.current_agent = None
            job.error = safe_error
            job.completed_at = completed_at
            saved_sources = list(job.state.get("sources") or [])
            evidence_saved = job.evidence_saved or len(saved_sources) > 0
            job.evidence_saved = evidence_saved

            try:
                self._repository.update_session(
                    job.user,
                    job.research_id,
                    {
                        "status": "failed",
                        "stage": "FAILED",
                        "error_message": safe_error,
                        "completed_at": completed_at,
                        "saved_sources": saved_sources,
                        "evidence_saved": evidence_saved,
                    },
                )
            except Exception as exc:
                logger.warning("Failed to persist failed status: %s", exc)
            self._emit_event_locked(
                job,
                "research_failed",
                safe_error,
                {
                    "failed_agent": failed_agent,
                    "error": safe_error,
                    "evidence_saved": evidence_saved,
                    "recoverable": evidence_saved,
                },
            )
            self._close_subscribers_locked(job)
