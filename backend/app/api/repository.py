"""Persistent repository layer for Supabase PostgreSQL (RLS) and local in-memory fallback."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import re
import threading
from typing import Any, Callable, Protocol
from uuid import UUID, uuid4

import httpx

from app.api.auth import AuthenticatedUser
from app.config import Settings, redact_secrets

INTERRUPTED_ERROR_MESSAGE = (
    "Research execution was interrupted by a server restart before completion. "
    "Use Retry Generation if research evidence was saved, or start a new research run."
)


class PersistenceError(RuntimeError):
    """Raised when persistent database operations fail."""


IMMUTABLE_SESSION_FIELDS: frozenset[str] = frozenset({"id", "user_id", "created_at"})
_POSTGREST_DELIMITER_RE = re.compile(r"[*,()]+")


def _normalize_uuid(value: Any, label: str) -> str:
    """Validate and normalize a UUID string to prevent malformed IDs or filter injection."""
    if not isinstance(value, str):
        raise PersistenceError(f"Invalid {label}: expected UUID string.")
    cleaned = value.strip()
    try:
        return str(UUID(cleaned))
    except ValueError as exc:
        raise PersistenceError(f"Invalid {label}: must be a valid UUID.") from exc


def _require_user_context(user: AuthenticatedUser | None) -> tuple[str, str]:
    """Validate authenticated user context before issuing any repository request."""
    if user is None:
        raise PersistenceError("Missing authorization context.")
    raw_token = user.access_token if isinstance(user.access_token, str) else ""
    cleaned_token = raw_token.strip()
    if not cleaned_token or any(ch in cleaned_token for ch in ("\r", "\n", "\x00")):
        raise PersistenceError("Missing or malformed authorization token.")
    normalized_user_id = _normalize_uuid(user.user_id, "user_id")
    return normalized_user_id, cleaned_token


def _escape_postgrest_ilike(raw_query: str) -> str:
    """Escape a user search string for safe use inside PostgREST `ilike.*<term>*`."""
    cleaned = raw_query.replace("\r", " ").replace("\n", " ").replace("\x00", "").strip()
    if not cleaned:
        return ""
    cleaned = cleaned.replace("\\", "\\\\")
    cleaned = cleaned.replace("%", "\\%")
    cleaned = cleaned.replace("_", "\\_")
    cleaned = _POSTGREST_DELIMITER_RE.sub(" ", cleaned)
    return " ".join(cleaned.split())


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def default_stage_for(status: str, final_status: str | None = None) -> str:
    """Derive a Phase 5 lifecycle stage when reading legacy rows."""
    if final_status == "REVIEW_FAILED":
        return "REVIEW_FAILED"
    mapping = {
        "queued": "QUEUED",
        "running": "RESEARCHING",
        "completed": "COMPLETED",
        "failed": "FAILED",
        "cancelled": "CANCELLED",
        "interrupted": "INTERRUPTED",
    }
    return mapping.get(status, "QUEUED")


DEFAULT_MAX_GENERATION_RETRIES = 3


def is_session_recoverable(
    *,
    status: str,
    stage: str,
    final_status: str | None,
    evidence_saved: bool,
    saved_sources: list[dict[str, Any]],
    retry_count: int = 0,
    max_retries: int | None = DEFAULT_MAX_GENERATION_RETRIES,
) -> bool:
    """Return True when a failed/interrupted/review-failed session has saved evidence and retries left."""
    if status in {"queued", "running"}:
        return False
    if not evidence_saved or not saved_sources:
        return False
    if max_retries is not None and retry_count >= max_retries:
        return False
    if final_status == "REVIEW_FAILED" or stage in {"FAILED", "INTERRUPTED", "REVIEW_FAILED", "EVIDENCE_SAVED"}:
        return True
    return status in {"failed", "interrupted"}


@dataclass
class PersistedSession:
    """Database record corresponding to public.research_sessions."""

    id: str
    user_id: str
    topic: str
    status: str
    final_status: str | None
    created_at: str
    started_at: str | None
    completed_at: str | None
    updated_at: str
    error_message: str | None
    stage: str = "QUEUED"
    saved_sources: list[dict[str, Any]] = field(default_factory=list)
    evidence_saved: bool = False
    retry_count: int = 0


@dataclass
class PersistedResult:
    """Database record corresponding to public.research_results."""

    id: str
    research_id: str
    sources: list[dict[str, Any]]
    report_markdown: str
    review_score: float | int | None
    review_feedback: str
    source_validation: dict[str, Any]
    final_status: str
    revision_count: int
    review_history: list[dict[str, Any]]
    created_at: str
    updated_at: str


@dataclass
class PersistedEvent:
    """Database record corresponding to public.research_events."""

    id: str
    research_id: str
    sequence_number: int
    event_type: str
    event_data: dict[str, Any]
    created_at: str


@dataclass
class PersistedProfile:
    """Database record corresponding to public.profiles."""

    id: str
    display_name: str
    created_at: str
    updated_at: str


class ResearchRepository(Protocol):
    """Repository interface shared by Supabase and in-memory persistence."""

    def create_session(
        self,
        user: AuthenticatedUser,
        research_id: str,
        topic: str,
        status: str,
        created_at: str,
        *,
        stage: str = "QUEUED",
    ) -> PersistedSession: ...

    def update_session(
        self,
        user: AuthenticatedUser,
        research_id: str,
        fields: dict[str, Any],
    ) -> PersistedSession | None: ...

    def get_session(
        self,
        user: AuthenticatedUser,
        research_id: str,
    ) -> PersistedSession | None: ...

    def list_sessions(
        self,
        user: AuthenticatedUser,
        *,
        q: str = "",
        status_filter: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]: ...

    def delete_session(self, user: AuthenticatedUser, research_id: str) -> bool: ...

    def upsert_result(
        self,
        user: AuthenticatedUser,
        research_id: str,
        payload: dict[str, Any],
    ) -> PersistedResult: ...

    def get_result(
        self,
        user: AuthenticatedUser,
        research_id: str,
    ) -> PersistedResult | None: ...

    def append_event(
        self,
        user: AuthenticatedUser,
        research_id: str,
        sequence_number: int,
        event_type: str,
        event_data: dict[str, Any],
        created_at: str,
    ) -> PersistedEvent: ...

    def list_events(
        self,
        user: AuthenticatedUser,
        research_id: str,
        *,
        after_sequence: int = 0,
    ) -> list[PersistedEvent]: ...

    def get_profile(self, user: AuthenticatedUser) -> PersistedProfile: ...

    def update_profile(
        self,
        user: AuthenticatedUser,
        display_name: str,
    ) -> PersistedProfile: ...

    def recover_interrupted_jobs(self) -> int: ...


class InMemoryResearchRepository:
    """Thread-safe in-memory repository enforcing strict per-user isolation."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._profiles: dict[str, PersistedProfile] = {}
        self._sessions: dict[str, PersistedSession] = {}
        self._results: dict[str, PersistedResult] = {}
        self._events: dict[str, list[PersistedEvent]] = {}

    def create_session(
        self,
        user: AuthenticatedUser,
        research_id: str,
        topic: str,
        status: str,
        created_at: str,
        *,
        stage: str = "QUEUED",
    ) -> PersistedSession:
        with self._lock:
            existing = self._sessions.get(research_id)
            if existing is not None and existing.user_id != user.user_id:
                raise PersistenceError("Cannot overwrite a session owned by another user.")
            session = PersistedSession(
                id=research_id,
                user_id=user.user_id,
                topic=topic,
                status=status,
                final_status=None,
                created_at=created_at,
                started_at=None,
                completed_at=None,
                updated_at=created_at,
                error_message=None,
                stage=stage,
                saved_sources=[],
                evidence_saved=False,
                retry_count=0,
            )
            self._sessions[research_id] = session
            self._events.setdefault(research_id, [])
            return session

    def update_session(
        self,
        user: AuthenticatedUser,
        research_id: str,
        fields: dict[str, Any],
    ) -> PersistedSession | None:
        with self._lock:
            session = self._sessions.get(research_id)
            if session is None or session.user_id != user.user_id:
                return None
            for key, value in fields.items():
                if key in IMMUTABLE_SESSION_FIELDS:
                    continue
                if hasattr(session, key):
                    if key == "saved_sources":
                        setattr(session, key, list(value or []))
                    else:
                        setattr(session, key, value)
            session.updated_at = _utc_now_iso()
            return session

    def get_session(
        self,
        user: AuthenticatedUser,
        research_id: str,
    ) -> PersistedSession | None:
        with self._lock:
            session = self._sessions.get(research_id)
            if session is None or session.user_id != user.user_id:
                return None
            return session

    def list_sessions(
        self,
        user: AuthenticatedUser,
        *,
        q: str = "",
        status_filter: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]:
        with self._lock:
            cleaned_q = q.strip().lower()
            items = [
                s
                for s in self._sessions.values()
                if s.user_id == user.user_id
                and (not cleaned_q or cleaned_q in s.topic.lower())
                and (not status_filter or s.status == status_filter)
            ]
            items.sort(key=lambda s: s.created_at, reverse=True)
            total = len(items)
            page = items[offset : offset + limit]

            rows: list[dict[str, Any]] = []
            for session in page:
                result = self._results.get(session.id)
                recoverable = is_session_recoverable(
                    status=session.status,
                    stage=session.stage,
                    final_status=session.final_status,
                    evidence_saved=session.evidence_saved,
                    saved_sources=session.saved_sources,
                    retry_count=session.retry_count,
                )
                rows.append(
                    {
                        "research_id": session.id,
                        "topic": session.topic,
                        "status": session.status,
                        "stage": session.stage,
                        "final_status": session.final_status,
                        "review_score": result.review_score if result else None,
                        "revision_count": result.revision_count if result else 0,
                        "retry_count": session.retry_count,
                        "evidence_saved": session.evidence_saved,
                        "recoverable": recoverable,
                        "created_at": session.created_at,
                        "started_at": session.started_at,
                        "completed_at": session.completed_at,
                        "updated_at": session.updated_at,
                        "error_message": session.error_message,
                    }
                )
            return rows, total

    def delete_session(self, user: AuthenticatedUser, research_id: str) -> bool:
        with self._lock:
            session = self._sessions.get(research_id)
            if session is None or session.user_id != user.user_id:
                return False
            self._sessions.pop(research_id, None)
            self._results.pop(research_id, None)
            self._events.pop(research_id, None)
            return True

    def upsert_result(
        self,
        user: AuthenticatedUser,
        research_id: str,
        payload: dict[str, Any],
    ) -> PersistedResult:
        with self._lock:
            session = self._sessions.get(research_id)
            if session is None or session.user_id != user.user_id:
                raise PersistenceError("Cannot store result for an unowned session.")

            now = _utc_now_iso()
            existing = self._results.get(research_id)
            result = PersistedResult(
                id=existing.id if existing else str(uuid4()),
                research_id=research_id,
                sources=list(payload.get("sources") or []),
                report_markdown=str(payload.get("report_markdown") or ""),
                review_score=payload.get("review_score"),
                review_feedback=str(payload.get("review_feedback") or ""),
                source_validation=dict(payload.get("source_validation") or {}),
                final_status=str(payload.get("final_status") or "NEEDS_REVISION"),
                revision_count=int(payload.get("revision_count") or 0),
                review_history=list(payload.get("review_history") or []),
                created_at=existing.created_at if existing else now,
                updated_at=now,
            )
            self._results[research_id] = result
            return result

    def get_result(
        self,
        user: AuthenticatedUser,
        research_id: str,
    ) -> PersistedResult | None:
        with self._lock:
            session = self._sessions.get(research_id)
            if session is None or session.user_id != user.user_id:
                return None
            return self._results.get(research_id)

    def append_event(
        self,
        user: AuthenticatedUser,
        research_id: str,
        sequence_number: int,
        event_type: str,
        event_data: dict[str, Any],
        created_at: str,
    ) -> PersistedEvent:
        with self._lock:
            session = self._sessions.get(research_id)
            if session is None or session.user_id != user.user_id:
                raise PersistenceError("Cannot append event to an unowned session.")

            event = PersistedEvent(
                id=str(uuid4()),
                research_id=research_id,
                sequence_number=sequence_number,
                event_type=event_type,
                event_data=dict(event_data),
                created_at=created_at,
            )
            self._events.setdefault(research_id, []).append(event)
            return event

    def list_events(
        self,
        user: AuthenticatedUser,
        research_id: str,
        *,
        after_sequence: int = 0,
    ) -> list[PersistedEvent]:
        with self._lock:
            session = self._sessions.get(research_id)
            if session is None or session.user_id != user.user_id:
                return []
            return [
                ev
                for ev in self._events.get(research_id, [])
                if ev.sequence_number > after_sequence
            ]

    def get_profile(self, user: AuthenticatedUser) -> PersistedProfile:
        with self._lock:
            profile = self._profiles.get(user.user_id)
            if profile is None:
                now = _utc_now_iso()
                default_name = user.email.split("@")[0] if user.email else "Researcher"
                profile = PersistedProfile(
                    id=user.user_id,
                    display_name=default_name,
                    created_at=now,
                    updated_at=now,
                )
                self._profiles[user.user_id] = profile
            return profile

    def update_profile(
        self,
        user: AuthenticatedUser,
        display_name: str,
    ) -> PersistedProfile:
        with self._lock:
            profile = self.get_profile(user)
            profile.display_name = display_name.strip()
            profile.updated_at = _utc_now_iso()
            return profile

    def recover_interrupted_jobs(self) -> int:
        with self._lock:
            count = 0
            now = _utc_now_iso()
            for session in self._sessions.values():
                if session.status in {"queued", "running"}:
                    session.status = "interrupted"
                    session.stage = "INTERRUPTED"
                    session.error_message = INTERRUPTED_ERROR_MESSAGE
                    session.completed_at = now
                    session.updated_at = now
                    count += 1
            return count


class SupabaseResearchRepository:
    """PostgreSQL repository backed by Supabase PostgREST enforcing user-JWT RLS."""

    def __init__(
        self,
        settings_loader: Callable[[], Settings],
        *,
        http_client: httpx.Client | None = None,
    ) -> None:
        self._settings_loader = settings_loader
        self._client = http_client or httpx.Client(timeout=15.0)

    def _headers(
        self,
        settings: Settings,
        bearer_token: str,
        *,
        prefer: str | None = None,
    ) -> dict[str, str]:
        headers = {
            "apikey": settings.supabase_anon_key,
            "Authorization": f"Bearer {bearer_token}",
            "Content-Type": "application/json",
        }
        if prefer:
            headers["Prefer"] = prefer
        return headers

    def _service_role_headers(
        self,
        settings: Settings,
        *,
        prefer: str | None = None,
    ) -> dict[str, str]:
        headers = {
            "apikey": settings.supabase_service_role_key,
            "Authorization": f"Bearer {settings.supabase_service_role_key}",
            "Content-Type": "application/json",
        }
        if prefer:
            headers["Prefer"] = prefer
        return headers

    def _request(
        self,
        method: str,
        path: str,
        *,
        bearer_token: str,
        settings: Settings,
        params: dict[str, str] | None = None,
        json_body: Any = None,
        prefer: str | None = None,
    ) -> httpx.Response:
        """Issue a user-JWT PostgREST request (RLS strictly enforced; no implicit fallback)."""
        url = f"{settings.supabase_url}/rest/v1/{path.lstrip('/')}"
        headers = self._headers(settings, bearer_token, prefer=prefer)
        try:
            return self._client.request(
                method,
                url,
                params=params,
                json=json_body,
                headers=headers,
            )
        except Exception as exc:
            safe = redact_secrets(str(exc), settings.secret_values() + (bearer_token,))
            raise PersistenceError(f"Database request failed: {safe}") from exc

    def _raise_for_db_error(
        self,
        response: httpx.Response,
        settings: Settings,
        *,
        extra_secrets: tuple[str, ...] = (),
    ) -> None:
        if response.status_code >= 400:
            safe = redact_secrets(
                response.text[:300],
                settings.secret_values() + extra_secrets,
            )
            raise PersistenceError(
                f"Database operation rejected ({response.status_code}): {safe}"
            )

    def _verify_session_owner_with_service_role(
        self,
        settings: Settings,
        *,
        research_id: str,
        user_id: str,
    ) -> bool:
        """Verify parent research_sessions ownership before any service-role write fallback."""
        normalized_research_id = _normalize_uuid(research_id, "research_id")
        normalized_user_id = _normalize_uuid(user_id, "user_id")
        url = f"{settings.supabase_url}/rest/v1/research_sessions"
        headers = self._service_role_headers(settings)
        try:
            res = self._client.request(
                "GET",
                url,
                params={
                    "select": "id,user_id",
                    "id": f"eq.{normalized_research_id}",
                    "user_id": f"eq.{normalized_user_id}",
                    "limit": "1",
                },
                headers=headers,
            )
        except Exception as exc:
            safe = redact_secrets(str(exc), settings.secret_values())
            raise PersistenceError(f"Ownership verification request failed: {safe}") from exc

        if res.status_code >= 400:
            return False

        rows = res.json()
        if not isinstance(rows, list) or not rows:
            return False
        row = rows[0]
        return (
            isinstance(row, dict)
            and str(row.get("id") or "") == normalized_research_id
            and str(row.get("user_id") or "") == normalized_user_id
        )

    def _execute_verified_service_fallback(
        self,
        method: str,
        path: str,
        *,
        settings: Settings,
        user_id: str,
        research_id: str,
        params: dict[str, str] | None = None,
        json_body: Any = None,
        prefer: str | None = None,
    ) -> httpx.Response:
        """Run a scoped service-role write ONLY after verifying session ownership."""
        if not settings.supabase_service_role_key:
            raise PersistenceError("Privileged fallback unavailable: service role key not configured.")

        normalized_user_id = _normalize_uuid(user_id, "user_id")
        normalized_research_id = _normalize_uuid(research_id, "research_id")

        if not self._verify_session_owner_with_service_role(
            settings,
            research_id=normalized_research_id,
            user_id=normalized_user_id,
        ):
            raise PersistenceError(
                "Authorization failed: session ownership could not be verified for privileged write."
            )

        url = f"{settings.supabase_url}/rest/v1/{path.lstrip('/')}"
        headers = self._service_role_headers(settings, prefer=prefer)
        try:
            response = self._client.request(
                method,
                url,
                params=params,
                json=json_body,
                headers=headers,
            )
        except Exception as exc:
            safe = redact_secrets(str(exc), settings.secret_values())
            raise PersistenceError(f"Database request failed: {safe}") from exc

        self._raise_for_db_error(response, settings)
        return response

    @staticmethod
    def _to_session(row: dict[str, Any]) -> PersistedSession:
        err = row.get("error_message")
        final_status = row.get("final_status")
        if isinstance(err, str) and err.startswith("REVIEW_FAILED:"):
            final_status = "REVIEW_FAILED"

        status = str(row["status"])
        stage = str(row.get("stage") or default_stage_for(status, final_status))
        saved_sources = list(row.get("saved_sources") or [])
        evidence_saved = bool(row.get("evidence_saved", bool(saved_sources)))

        return PersistedSession(
            id=str(row["id"]),
            user_id=str(row["user_id"]),
            topic=str(row["topic"]),
            status=status,
            final_status=final_status,
            created_at=str(row["created_at"]),
            started_at=row.get("started_at"),
            completed_at=row.get("completed_at"),
            updated_at=str(row["updated_at"]),
            error_message=err,
            stage=stage,
            saved_sources=saved_sources,
            evidence_saved=evidence_saved,
            retry_count=int(row.get("retry_count") or 0),
        )

    @staticmethod
    def _to_result(row: dict[str, Any]) -> PersistedResult:
        raw_score = row.get("review_score")
        score: float | int | None
        if raw_score is None:
            score = None
        else:
            f_score = float(raw_score)
            score = int(f_score) if f_score.is_integer() else f_score

        history = list(row.get("review_history") or [])
        final_status = str(row.get("final_status") or "NEEDS_REVISION")
        if (
            history
            and isinstance(history[-1], dict)
            and history[-1].get("decision") == "REVIEW_FAILED"
        ):
            final_status = "REVIEW_FAILED"

        return PersistedResult(
            id=str(row["id"]),
            research_id=str(row["research_id"]),
            sources=list(row.get("sources") or []),
            report_markdown=str(row.get("report_markdown") or ""),
            review_score=score,
            review_feedback=str(row.get("review_feedback") or ""),
            source_validation=dict(row.get("source_validation") or {}),
            final_status=final_status,
            revision_count=int(row.get("revision_count") or 0),
            review_history=history,
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    def create_session(
        self,
        user: AuthenticatedUser,
        research_id: str,
        topic: str,
        status: str,
        created_at: str,
        *,
        stage: str = "QUEUED",
    ) -> PersistedSession:
        user_id, access_token = _require_user_context(user)
        normalized_research_id = _normalize_uuid(research_id, "research_id")
        settings = self._settings_loader()
        res = self._request(
            "POST",
            "research_sessions",
            bearer_token=access_token,
            settings=settings,
            json_body={
                "id": normalized_research_id,
                "user_id": user_id,
                "topic": topic,
                "status": status,
                "stage": stage,
                "created_at": created_at,
            },
            prefer="return=representation",
        )
        self._raise_for_db_error(res, settings, extra_secrets=(access_token,))
        rows = res.json()
        return self._to_session(rows[0])

    def update_session(
        self,
        user: AuthenticatedUser,
        research_id: str,
        fields: dict[str, Any],
    ) -> PersistedSession | None:
        user_id, access_token = _require_user_context(user)
        normalized_research_id = _normalize_uuid(research_id, "research_id")
        settings = self._settings_loader()
        db_fields = {
            k: v for k, v in fields.items() if k not in IMMUTABLE_SESSION_FIELDS
        }
        params = {
            "id": f"eq.{normalized_research_id}",
            "user_id": f"eq.{user_id}",
        }

        res = self._request(
            "PATCH",
            "research_sessions",
            bearer_token=access_token,
            settings=settings,
            params=params,
            json_body=db_fields,
            prefer="return=representation",
        )
        if res.status_code == 401 and settings.supabase_service_role_key:
            res = self._execute_verified_service_fallback(
                "PATCH",
                "research_sessions",
                settings=settings,
                user_id=user_id,
                research_id=normalized_research_id,
                params=params,
                json_body=db_fields,
                prefer="return=representation",
            )
        else:
            self._raise_for_db_error(res, settings, extra_secrets=(access_token,))
        rows = res.json()
        return self._to_session(rows[0]) if rows else None

    def get_session(
        self,
        user: AuthenticatedUser,
        research_id: str,
    ) -> PersistedSession | None:
        user_id, access_token = _require_user_context(user)
        normalized_research_id = _normalize_uuid(research_id, "research_id")
        settings = self._settings_loader()
        res = self._request(
            "GET",
            "research_sessions",
            bearer_token=access_token,
            settings=settings,
            params={
                "select": "*",
                "id": f"eq.{normalized_research_id}",
                "user_id": f"eq.{user_id}",
            },
        )
        self._raise_for_db_error(res, settings, extra_secrets=(access_token,))
        rows = res.json()
        return self._to_session(rows[0]) if rows else None

    def list_sessions(
        self,
        user: AuthenticatedUser,
        *,
        q: str = "",
        status_filter: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]:
        user_id, access_token = _require_user_context(user)
        settings = self._settings_loader()
        params: dict[str, str] = {
            "select": (
                "id,topic,status,stage,final_status,evidence_saved,retry_count,"
                "saved_sources,created_at,started_at,completed_at,updated_at,"
                "error_message,research_results(review_score,revision_count)"
            ),
            "user_id": f"eq.{user_id}",
            "order": "created_at.desc",
            "limit": str(limit),
            "offset": str(offset),
        }
        if q.strip():
            escaped = _escape_postgrest_ilike(q)
            if not escaped:
                return [], 0
            params["topic"] = f"ilike.*{escaped}*"
        if status_filter:
            params["status"] = f"eq.{status_filter}"

        res = self._request(
            "GET",
            "research_sessions",
            bearer_token=access_token,
            settings=settings,
            params=params,
            prefer="count=exact",
        )
        self._raise_for_db_error(res, settings, extra_secrets=(access_token,))

        total = 0
        content_range = res.headers.get("content-range", "")
        if "/" in content_range:
            raw_total = content_range.split("/")[-1]
            if raw_total.isdigit():
                total = int(raw_total)

        rows: list[dict[str, Any]] = []
        for item in res.json():
            raw_res = item.get("research_results")
            result_obj = raw_res[0] if isinstance(raw_res, list) and raw_res else (
                raw_res if isinstance(raw_res, dict) else None
            )
            raw_score = result_obj.get("review_score") if result_obj else None
            score: float | int | None = None
            if raw_score is not None:
                f_score = float(raw_score)
                score = int(f_score) if f_score.is_integer() else f_score

            status = str(item["status"])
            err = item.get("error_message")
            final_status = item.get("final_status")
            if isinstance(err, str) and err.startswith("REVIEW_FAILED:"):
                final_status = "REVIEW_FAILED"

            stage = str(item.get("stage") or default_stage_for(status, final_status))
            saved_sources = list(item.get("saved_sources") or [])
            evidence_saved = bool(item.get("evidence_saved", bool(saved_sources)))
            retry_count_val = int(item.get("retry_count") or 0)
            recoverable = is_session_recoverable(
                status=status,
                stage=stage,
                final_status=final_status,
                evidence_saved=evidence_saved,
                saved_sources=saved_sources,
                retry_count=retry_count_val,
            )

            rows.append(
                {
                    "research_id": str(item["id"]),
                    "topic": str(item["topic"]),
                    "status": status,
                    "stage": stage,
                    "final_status": final_status,
                    "review_score": score,
                    "revision_count": int(result_obj.get("revision_count") or 0)
                    if result_obj
                    else 0,
                    "retry_count": int(item.get("retry_count") or 0),
                    "evidence_saved": evidence_saved,
                    "recoverable": recoverable,
                    "created_at": str(item["created_at"]),
                    "started_at": item.get("started_at"),
                    "completed_at": item.get("completed_at"),
                    "updated_at": str(item["updated_at"]),
                    "error_message": err,
                }
            )
        if total == 0 and rows:
            total = offset + len(rows)
        return rows, total

    def delete_session(self, user: AuthenticatedUser, research_id: str) -> bool:
        user_id, access_token = _require_user_context(user)
        normalized_research_id = _normalize_uuid(research_id, "research_id")
        settings = self._settings_loader()
        res = self._request(
            "DELETE",
            "research_sessions",
            bearer_token=access_token,
            settings=settings,
            params={
                "id": f"eq.{normalized_research_id}",
                "user_id": f"eq.{user_id}",
            },
            prefer="return=representation",
        )
        self._raise_for_db_error(res, settings, extra_secrets=(access_token,))
        rows = res.json()
        return len(rows) > 0

    def upsert_result(
        self,
        user: AuthenticatedUser,
        research_id: str,
        payload: dict[str, Any],
    ) -> PersistedResult:
        user_id, access_token = _require_user_context(user)
        normalized_research_id = _normalize_uuid(research_id, "research_id")
        settings = self._settings_loader()
        final_status = str(payload.get("final_status") or "NEEDS_REVISION")
        body = {
            "research_id": normalized_research_id,
            "sources": list(payload.get("sources") or []),
            "report_markdown": str(payload.get("report_markdown") or ""),
            "review_score": payload.get("review_score"),
            "review_feedback": str(payload.get("review_feedback") or ""),
            "source_validation": dict(payload.get("source_validation") or {}),
            "final_status": final_status,
            "revision_count": int(payload.get("revision_count") or 0),
            "review_history": list(payload.get("review_history") or []),
        }
        params = {"on_conflict": "research_id"}
        res = self._request(
            "POST",
            "research_results",
            bearer_token=access_token,
            settings=settings,
            params=params,
            json_body=body,
            prefer="resolution=merge-duplicates,return=representation",
        )
        if res.status_code == 401 and settings.supabase_service_role_key:
            res = self._execute_verified_service_fallback(
                "POST",
                "research_results",
                settings=settings,
                user_id=user_id,
                research_id=normalized_research_id,
                params=params,
                json_body=body,
                prefer="resolution=merge-duplicates,return=representation",
            )
        else:
            self._raise_for_db_error(res, settings, extra_secrets=(access_token,))
        rows = res.json()
        return self._to_result(rows[0])

    def get_result(
        self,
        user: AuthenticatedUser,
        research_id: str,
    ) -> PersistedResult | None:
        _, access_token = _require_user_context(user)
        normalized_research_id = _normalize_uuid(research_id, "research_id")
        settings = self._settings_loader()
        res = self._request(
            "GET",
            "research_results",
            bearer_token=access_token,
            settings=settings,
            params={
                "select": "*",
                "research_id": f"eq.{normalized_research_id}",
            },
        )
        self._raise_for_db_error(res, settings, extra_secrets=(access_token,))
        rows = res.json()
        return self._to_result(rows[0]) if rows else None

    def append_event(
        self,
        user: AuthenticatedUser,
        research_id: str,
        sequence_number: int,
        event_type: str,
        event_data: dict[str, Any],
        created_at: str,
    ) -> PersistedEvent:
        user_id, access_token = _require_user_context(user)
        normalized_research_id = _normalize_uuid(research_id, "research_id")
        settings = self._settings_loader()
        body = {
            "research_id": normalized_research_id,
            "sequence_number": sequence_number,
            "event_type": event_type,
            "event_data": event_data,
            "created_at": created_at,
        }
        res = self._request(
            "POST",
            "research_events",
            bearer_token=access_token,
            settings=settings,
            json_body=body,
            prefer="return=representation",
        )
        if res.status_code == 401 and settings.supabase_service_role_key:
            res = self._execute_verified_service_fallback(
                "POST",
                "research_events",
                settings=settings,
                user_id=user_id,
                research_id=normalized_research_id,
                json_body=body,
                prefer="return=representation",
            )
        else:
            self._raise_for_db_error(res, settings, extra_secrets=(access_token,))
        row = res.json()[0]
        return PersistedEvent(
            id=str(row["id"]),
            research_id=str(row["research_id"]),
            sequence_number=int(row["sequence_number"]),
            event_type=str(row["event_type"]),
            event_data=dict(row.get("event_data") or {}),
            created_at=str(row["created_at"]),
        )

    def list_events(
        self,
        user: AuthenticatedUser,
        research_id: str,
        *,
        after_sequence: int = 0,
    ) -> list[PersistedEvent]:
        _, access_token = _require_user_context(user)
        normalized_research_id = _normalize_uuid(research_id, "research_id")
        settings = self._settings_loader()
        res = self._request(
            "GET",
            "research_events",
            bearer_token=access_token,
            settings=settings,
            params={
                "select": "*",
                "research_id": f"eq.{normalized_research_id}",
                "sequence_number": f"gt.{after_sequence}",
                "order": "sequence_number.asc",
            },
        )
        self._raise_for_db_error(res, settings, extra_secrets=(access_token,))
        return [
            PersistedEvent(
                id=str(row["id"]),
                research_id=str(row["research_id"]),
                sequence_number=int(row["sequence_number"]),
                event_type=str(row["event_type"]),
                event_data=dict(row.get("event_data") or {}),
                created_at=str(row["created_at"]),
            )
            for row in res.json()
        ]

    def get_profile(self, user: AuthenticatedUser) -> PersistedProfile:
        user_id, access_token = _require_user_context(user)
        settings = self._settings_loader()
        res = self._request(
            "GET",
            "profiles",
            bearer_token=access_token,
            settings=settings,
            params={"select": "*", "id": f"eq.{user_id}"},
        )
        self._raise_for_db_error(res, settings, extra_secrets=(access_token,))
        rows = res.json()
        if rows:
            row = rows[0]
            return PersistedProfile(
                id=str(row["id"]),
                display_name=str(row.get("display_name") or ""),
                created_at=str(row["created_at"]),
                updated_at=str(row["updated_at"]),
            )

        default_name = user.email.split("@")[0] if user.email else "Researcher"
        created_res = self._request(
            "POST",
            "profiles",
            bearer_token=access_token,
            settings=settings,
            json_body={"id": user_id, "display_name": default_name},
            prefer="return=representation",
        )
        self._raise_for_db_error(created_res, settings, extra_secrets=(access_token,))
        created = created_res.json()[0]
        return PersistedProfile(
            id=str(created["id"]),
            display_name=str(created.get("display_name") or ""),
            created_at=str(created["created_at"]),
            updated_at=str(created["updated_at"]),
        )

    def update_profile(
        self,
        user: AuthenticatedUser,
        display_name: str,
    ) -> PersistedProfile:
        user_id, access_token = _require_user_context(user)
        settings = self._settings_loader()
        _ = self.get_profile(user)
        res = self._request(
            "PATCH",
            "profiles",
            bearer_token=access_token,
            settings=settings,
            params={"id": f"eq.{user_id}"},
            json_body={"display_name": display_name.strip()},
            prefer="return=representation",
        )
        self._raise_for_db_error(res, settings, extra_secrets=(access_token,))
        row = res.json()[0]
        return PersistedProfile(
            id=str(row["id"]),
            display_name=str(row.get("display_name") or ""),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    def recover_interrupted_jobs(self) -> int:
        import logging

        settings = self._settings_loader()
        if not settings.supabase_url or not settings.supabase_service_role_key:
            logging.getLogger(__name__).warning(
                "Skipping startup interrupted-job sweep: SUPABASE_SERVICE_ROLE_KEY is not configured. "
                "Orphaned queued/running sessions will be reconciled lazily when opened by their owner."
            )
            return 0
        url = f"{settings.supabase_url}/rest/v1/research_sessions"
        headers = {
            "apikey": settings.supabase_service_role_key,
            "Authorization": f"Bearer {settings.supabase_service_role_key}",
            "Content-Type": "application/json",
            "Prefer": "return=representation",
        }
        try:
            res = self._client.patch(
                url,
                params={"status": "in.(queued,running)"},
                json={
                    "status": "interrupted",
                    "stage": "INTERRUPTED",
                    "error_message": INTERRUPTED_ERROR_MESSAGE,
                    "completed_at": _utc_now_iso(),
                },
                headers=headers,
            )
            if res.status_code >= 400:
                return 0
            rows = res.json()
            return len(rows) if isinstance(rows, list) else 0
        except Exception:
            return 0
