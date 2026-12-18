"""Thread-safe, request-isolated job manager for running LangGraph research workflows."""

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
from app.api.schemas import (
    AgentPhaseStatus,
    ResearchEvent,
    ResearchJobStatus,
    ResearchResultResponse,
    ResearchStatusResponse,
)
from app.config import ConfigError, Settings, load_settings, redact_secrets
from app.graph.state import AgentState
from app.graph.workflow import DEFAULT_MAX_REVISIONS, build_workflow, create_initial_state
from app.tools import TavilySearchError

logger = logging.getLogger(__name__)

TERMINAL_STATUSES: set[ResearchJobStatus] = {"completed", "failed", "cancelled"}


class JobNotFoundError(KeyError):
    """Raised when a requested research_id does not exist."""


class JobNotCompletedError(RuntimeError):
    """Raised when requesting final results for a non-completed job."""


class ConcurrencyLimitError(RuntimeError):
    """Raised when too many research jobs are active simultaneously."""


def _utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp."""
    return datetime.now(timezone.utc).isoformat()


@dataclass
class _Subscriber:
    loop: asyncio.AbstractEventLoop
    queue: asyncio.Queue[ResearchEvent | None]


@dataclass
class ResearchJob:
    """Isolated per-request execution record for a single research topic."""

    research_id: str
    topic: str
    state: AgentState
    created_at: str
    updated_at: str
    status: ResearchJobStatus = "queued"
    current_agent: str | None = None
    agent_states: dict[str, AgentPhaseStatus] = field(
        default_factory=lambda: {
            "researcher": "pending",
            "writer": "pending",
            "reviewer": "pending",
        }
    )
    error: str | None = None
    completed_at: str | None = None
    events: list[ResearchEvent] = field(default_factory=list)
    subscribers: list[_Subscriber] = field(default_factory=list)
    cancel_event: threading.Event = field(default_factory=threading.Event)


class ResearchJobManager:
    """Manages isolated background execution and SSE streaming for research jobs."""

    def __init__(
        self,
        *,
        settings_loader: Callable[[], Settings] = load_settings,
        workflow_factory: Callable[[Settings], Any] | None = None,
        max_concurrent_jobs: int = 3,
    ) -> None:
        self._settings_loader = settings_loader
        self._workflow_factory = workflow_factory or (lambda s: build_workflow(s))
        self._max_concurrent_jobs = max(1, int(max_concurrent_jobs))
        self._lock = threading.RLock()
        self._jobs: dict[str, ResearchJob] = {}
        self._executor = ThreadPoolExecutor(
            max_workers=self._max_concurrent_jobs,
            thread_name_prefix="researchflow-worker",
        )

    def active_job_count(self) -> int:
        """Return the number of queued or running research jobs."""
        with self._lock:
            return sum(1 for job in self._jobs.values() if job.status in {"queued", "running"})

    def start_job(self, topic: str) -> ResearchJob:
        """Validate configuration and enqueue an isolated research job."""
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
            job = ResearchJob(
                research_id=research_id,
                topic=cleaned_topic,
                state=create_initial_state(cleaned_topic),
                created_at=now,
                updated_at=now,
            )
            self._jobs[research_id] = job

        self._executor.submit(self._execute_job, research_id, settings)
        return job

    def cancel_job(self, research_id: str) -> ResearchStatusResponse:
        """Request cancellation for a queued or running research job."""
        with self._lock:
            job = self._jobs.get(research_id)
            if job is None:
                raise JobNotFoundError(research_id)

            if job.status in TERMINAL_STATUSES:
                return self._build_status_locked(job)

            job.cancel_event.set()
            if job.status == "queued":
                self._mark_cancelled_locked(job)
            return self._build_status_locked(job)

    def get_status(self, research_id: str) -> ResearchStatusResponse:
        """Return the current status snapshot for a job."""
        with self._lock:
            job = self._jobs.get(research_id)
            if job is None:
                raise JobNotFoundError(research_id)
            return self._build_status_locked(job)

    def get_result(self, research_id: str) -> ResearchResultResponse:
        """Return the final result for a completed job."""
        with self._lock:
            job = self._jobs.get(research_id)
            if job is None:
                raise JobNotFoundError(research_id)

            if job.status in {"queued", "running"}:
                raise JobNotCompletedError("Research job is still in progress.")
            if job.status == "failed":
                raise JobNotCompletedError(job.error or "Research job failed.")
            if job.status == "cancelled":
                raise JobNotCompletedError("Research job was cancelled.")

            state = job.state
            history = list(state.get("review_history") or [])
            latest_score = history[-1].get("score") if history else None
            source_validation = state.get("source_validation") or None

            return ResearchResultResponse(
                research_id=job.research_id,
                topic=job.topic,
                status=job.status,
                sources=list(state.get("sources") or []),
                report=state.get("report", ""),
                review=state.get("review", ""),
                approved=bool(state.get("approved")),
                final_status=state.get("final_status")
                or ("APPROVED" if state.get("approved") else "NEEDS_REVISION"),
                revision_count=int(state.get("revision_count") or 0),
                max_revisions=int(state.get("max_revisions", DEFAULT_MAX_REVISIONS)),
                latest_score=latest_score,
                review_history=history,
                source_validation=source_validation,
                created_at=job.created_at,
                completed_at=job.completed_at,
            )

    def subscribe(
        self,
        research_id: str,
        *,
        last_event_id: int = 0,
    ) -> tuple[list[ResearchEvent], bool, asyncio.Queue[ResearchEvent | None] | None]:
        """Atomically fetch missed events and register a live subscriber if not terminal."""
        loop = asyncio.get_running_loop()
        with self._lock:
            job = self._jobs.get(research_id)
            if job is None:
                raise JobNotFoundError(research_id)

            replay = [event for event in job.events if event.id > last_event_id]
            if job.status in TERMINAL_STATUSES:
                return replay, True, None

            queue: asyncio.Queue[ResearchEvent | None] = asyncio.Queue()
            job.subscribers.append(_Subscriber(loop=loop, queue=queue))
            return replay, False, queue

    def unsubscribe(
        self,
        research_id: str,
        queue: asyncio.Queue[ResearchEvent | None] | None,
    ) -> None:
        """Remove a client queue on SSE disconnect."""
        if queue is None:
            return
        with self._lock:
            job = self._jobs.get(research_id)
            if job is None:
                return
            job.subscribers = [sub for sub in job.subscribers if sub.queue is not queue]

    def shutdown(self) -> None:
        """Release background worker threads cleanly."""
        self._executor.shutdown(wait=False, cancel_futures=True)

    def _build_status_locked(self, job: ResearchJob) -> ResearchStatusResponse:
        state = job.state
        history = list(state.get("review_history") or [])
        latest = history[-1] if history else {}
        return ResearchStatusResponse(
            research_id=job.research_id,
            topic=job.topic,
            status=job.status,
            current_agent=job.current_agent,  # type: ignore[arg-type]
            agent_states=dict(job.agent_states),  # type: ignore[arg-type]
            source_count=len(state.get("sources") or []),
            revision_count=int(state.get("revision_count") or 0),
            max_revisions=int(state.get("max_revisions", DEFAULT_MAX_REVISIONS)),
            latest_score=latest.get("score"),
            latest_decision=latest.get("decision"),
            final_status=state.get("final_status") or None,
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
        event = ResearchEvent(
            id=len(job.events) + 1,
            research_id=job.research_id,
            event_type=event_type,
            timestamp=now,
            status=job.status,
            message=message,
            metadata=metadata or {},
        )
        job.events.append(event)
        for sub in list(job.subscribers):
            if not sub.loop.is_closed():
                sub.loop.call_soon_threadsafe(sub.queue.put_nowait, event)
        return event

    def _close_subscribers_locked(self, job: ResearchJob) -> None:
        for sub in list(job.subscribers):
            if not sub.loop.is_closed():
                sub.loop.call_soon_threadsafe(sub.queue.put_nowait, None)
        job.subscribers.clear()

    def _mark_cancelled_locked(self, job: ResearchJob) -> None:
        if job.status in TERMINAL_STATUSES:
            return
        if job.current_agent and job.agent_states.get(job.current_agent) == "running":
            job.agent_states[job.current_agent] = "failed"
        job.status = "cancelled"
        job.current_agent = None
        job.error = "Research job was cancelled."
        job.completed_at = _utc_now_iso()
        self._emit_event_locked(
            job,
            "research_failed",
            "Research workflow was cancelled.",
            {"cancelled": True},
        )
        self._close_subscribers_locked(job)

    def _execute_job(self, research_id: str, settings: Settings) -> None:
        """Run the synchronous LangGraph workflow for one job in a worker thread."""
        with self._lock:
            job = self._jobs.get(research_id)
            if job is None or job.cancel_event.is_set() or job.status == "cancelled":
                if job is not None and job.status != "cancelled":
                    self._mark_cancelled_locked(job)
                return

            job.status = "running"
            job.current_agent = "researcher"
            job.agent_states["researcher"] = "running"
            self._emit_event_locked(
                job,
                "research_started",
                f"Research workflow started for '{job.topic}'.",
                {"topic": job.topic, "max_revisions": job.state.get("max_revisions", DEFAULT_MAX_REVISIONS)},
            )
            self._emit_event_locked(
                job,
                "researcher_started",
                "Researcher agent is searching web sources via Tavily.",
                {"agent": "researcher"},
            )
            initial_state = dict(job.state)

        try:
            workflow = self._workflow_factory(settings)
            for update in workflow.stream(initial_state, stream_mode="updates"):
                with self._lock:
                    if job.cancel_event.is_set():
                        self._mark_cancelled_locked(job)
                        return

                    if "researcher" in update:
                        job.state.update(update["researcher"])
                        sources = list(job.state.get("sources") or [])
                        job.agent_states["researcher"] = "completed"
                        job.agent_states["writer"] = "running"
                        job.current_agent = "writer"
                        self._emit_event_locked(
                            job,
                            "researcher_completed",
                            f"Retrieved {len(sources)} source(s).",
                            {
                                "agent": "researcher",
                                "source_count": len(sources),
                                "sources": [
                                    {"title": s.get("title", ""), "url": s.get("url", "")}
                                    for s in sources
                                ],
                            },
                        )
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
                        job.agent_states["writer"] = "completed"
                        job.agent_states["reviewer"] = "running"
                        job.current_agent = "reviewer"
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

                        job.agent_states["reviewer"] = "completed"
                        self._emit_event_locked(
                            job,
                            "reviewer_completed",
                            f"Reviewer decision: {decision} (Score: {latest.get('score', 'N/A')}/10).",
                            {
                                "agent": "reviewer",
                                "revision_count": rev_count,
                                "score": latest.get("score"),
                                "decision": decision,
                                "revision_feedback": job.state.get("revision_feedback", ""),
                                "citation_coverage_percent": source_validation.get(
                                    "citation_coverage_percent"
                                ),
                                "review_history": history,
                            },
                        )

                        effective_max = max(0, min(max_revs, DEFAULT_MAX_REVISIONS))
                        if not approved and rev_count < effective_max:
                            next_rev = rev_count + 1
                            job.agent_states["writer"] = "running"
                            job.current_agent = "writer"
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
                job.status = "completed"
                job.current_agent = None
                job.completed_at = _utc_now_iso()
                self._emit_event_locked(
                    job,
                    "research_completed",
                    f"Research workflow completed with status: {final_status}.",
                    {
                        "final_status": final_status,
                        "approved": bool(job.state.get("approved")),
                        "revision_count": int(job.state.get("revision_count") or 0),
                        "latest_score": latest_score,
                        "source_count": len(job.state.get("sources") or []),
                    },
                )
                self._close_subscribers_locked(job)

        except (ConfigError, TavilySearchError, AgentExecutionError) as exc:
            safe_error = redact_secrets(
                str(exc),
                (settings.google_api_key, settings.tavily_api_key),
            )
            self._handle_failure(research_id, safe_error)
        except Exception as exc:
            logger.exception("Unexpected error during research job %s", research_id)
            safe_detail = redact_secrets(
                str(exc),
                (settings.google_api_key, settings.tavily_api_key),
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
            job.status = "failed"
            job.current_agent = None
            job.error = safe_error
            job.completed_at = _utc_now_iso()
            self._emit_event_locked(
                job,
                "research_failed",
                safe_error,
                {"failed_agent": failed_agent, "error": safe_error},
            )
            self._close_subscribers_locked(job)
