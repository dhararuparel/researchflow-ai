"""Pydantic request, response, and SSE event schemas for the ResearchFlow AI API."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

ResearchJobStatus = Literal[
    "queued",
    "running",
    "completed",
    "failed",
    "cancelled",
    "interrupted",
]
ResearchStage = Literal[
    "QUEUED",
    "RESEARCHING",
    "EVIDENCE_SAVED",
    "GENERATING",
    "REVIEWING",
    "COMPLETED",
    "FAILED",
    "REVIEW_FAILED",
    "CANCELLED",
    "INTERRUPTED",
]
AgentPhaseStatus = Literal["pending", "running", "completed", "failed"]


class ErrorResponse(BaseModel):
    """Consistent JSON error payload returned by API endpoints."""

    detail: str


class HealthResponse(BaseModel):
    """Public health check response without exposing secrets."""

    status: Literal["ok"]
    service: str
    model: str
    config_ready: bool
    auth_configured: bool
    supabase_configured: bool
    active_jobs: int


class ProfileResponse(BaseModel):
    """Authenticated user's profile payload."""

    id: str
    email: str | None = None
    display_name: str
    created_at: str
    updated_at: str


class ProfileUpdateRequest(BaseModel):
    """Payload to update the current user's display name."""

    display_name: str = Field(..., min_length=1, max_length=80)

    @field_validator("display_name", mode="before")
    @classmethod
    def _strip_name(cls, value: Any) -> str:
        if not isinstance(value, str):
            raise ValueError("Display name must be a string.")
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Display name cannot be empty.")
        return cleaned


class ResearchCreateRequest(BaseModel):
    """Payload to start a new research job."""

    topic: str = Field(..., min_length=3, max_length=300)

    @field_validator("topic", mode="before")
    @classmethod
    def _strip_topic(cls, value: Any) -> str:
        if not isinstance(value, str):
            raise ValueError("Research topic must be a string.")
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise ValueError("Research topic must be at least 3 characters.")
        if len(cleaned) > 300:
            raise ValueError("Research topic must be 300 characters or fewer.")
        return cleaned


class ResearchCreateResponse(BaseModel):
    """Response returned when a research job or retry is accepted."""

    research_id: str
    topic: str
    status: ResearchJobStatus
    stage: ResearchStage = "QUEUED"
    retry_count: int = 0
    created_at: str
    max_revisions: int


class ResearchSourceResponse(BaseModel):
    """Structured retrieved source item."""

    title: str
    url: str
    content: str
    score: float


class ReviewHistoryEntryResponse(BaseModel):
    """Recorded evaluation from a single Reviewer pass."""

    revision_number: int
    score: int | float
    decision: Literal["APPROVED", "NEEDS_REVISION", "REVIEW_FAILED"]
    factual_consistency: str = ""
    citation_coverage: str = ""
    relevance: str = ""
    completeness: str = ""
    clarity: str = ""
    unsupported_claims: str = ""
    strengths: list[str] = Field(default_factory=list)
    weaknesses: list[str] = Field(default_factory=list)
    suggested_improvements: list[str] = Field(default_factory=list)
    revision_feedback: str = ""
    citation_coverage_percent: float = 0.0


class SourceValidationResponse(BaseModel):
    """URL syntax and deduplication validation summary."""

    total_sources: int
    valid_urls: list[str]
    empty_url_indices: list[int]
    malformed_urls: list[str]
    duplicate_url_count: int = 0
    all_urls_valid: bool


class CitationValidationResponse(BaseModel):
    """Deterministic source-matching and citation coverage metrics."""

    source_validation: SourceValidationResponse
    cited_source_urls: list[str]
    uncited_source_urls: list[str]
    unmatched_report_urls: list[str]
    has_references_section: bool
    citation_coverage: float
    citation_coverage_percent: float
    disclaimer: str


class ResearchStatusResponse(BaseModel):
    """Current lifecycle and per-agent progress snapshot for a job."""

    research_id: str
    topic: str
    status: ResearchJobStatus
    stage: ResearchStage = "QUEUED"
    current_agent: Literal["researcher", "writer", "reviewer"] | None
    agent_states: dict[Literal["researcher", "writer", "reviewer"], AgentPhaseStatus]
    source_count: int
    evidence_saved: bool = False
    recoverable: bool = False
    retry_count: int = 0
    revision_count: int
    max_revisions: int
    latest_score: int | float | None
    latest_decision: str | None
    final_status: str | None
    error: str | None
    created_at: str
    updated_at: str
    completed_at: str | None
    events_count: int


class ResearchResultResponse(BaseModel):
    """Completed (or review-failed preserved) research payload including report and sources."""

    research_id: str
    topic: str
    status: ResearchJobStatus
    stage: ResearchStage = "COMPLETED"
    sources: list[ResearchSourceResponse]
    report: str
    review: str
    approved: bool
    final_status: str
    revision_count: int
    max_revisions: int
    retry_count: int = 0
    latest_score: int | float | None
    review_history: list[ReviewHistoryEntryResponse]
    source_validation: CitationValidationResponse | None
    created_at: str
    completed_at: str | None


class ResearchSessionSummary(BaseModel):
    """Persistent research history item owned by the authenticated user."""

    research_id: str
    topic: str
    status: ResearchJobStatus
    stage: ResearchStage = "QUEUED"
    final_status: str | None = None
    review_score: int | float | None = None
    revision_count: int = 0
    retry_count: int = 0
    evidence_saved: bool = False
    recoverable: bool = False
    created_at: str
    started_at: str | None = None
    completed_at: str | None = None
    updated_at: str
    error_message: str | None = None


class ResearchHistoryResponse(BaseModel):
    """Paginated persistent research history response."""

    items: list[ResearchSessionSummary]
    total: int
    limit: int
    offset: int


class ResearchSessionDetailResponse(BaseModel):
    """Combined session metadata and optional completed result."""

    session: ResearchSessionSummary
    result: ResearchResultResponse | None = None
    events_count: int = 0


class DeleteResearchResponse(BaseModel):
    """Confirmation of cascaded session deletion."""

    deleted: bool
    research_id: str


class ResearchEvent(BaseModel):
    """Structured Server-Sent Event payload for live research progress."""

    id: int
    research_id: str
    event_type: str
    timestamp: str
    status: ResearchJobStatus
    stage: ResearchStage = "QUEUED"
    message: str
    metadata: dict[str, Any] = Field(default_factory=dict)
