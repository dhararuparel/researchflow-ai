"""Pydantic request, response, and SSE event schemas for the ResearchFlow AI API."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

ResearchJobStatus = Literal["queued", "running", "completed", "failed", "cancelled"]
AgentPhaseStatus = Literal["pending", "running", "completed", "failed"]


class ErrorResponse(BaseModel):
    """Consistent JSON error payload returned by API endpoints."""

    detail: str


class HealthResponse(BaseModel):
    """Health check response without exposing secrets."""

    status: Literal["ok"]
    service: str
    model: str
    config_ready: bool
    active_jobs: int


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
    """Response returned when a research job is accepted."""

    research_id: str
    topic: str
    status: ResearchJobStatus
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
    decision: Literal["APPROVED", "NEEDS_REVISION"]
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
    duplicate_url_count: int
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
    current_agent: Literal["researcher", "writer", "reviewer"] | None
    agent_states: dict[Literal["researcher", "writer", "reviewer"], AgentPhaseStatus]
    source_count: int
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
    """Completed research job payload including report, sources, and reviews."""

    research_id: str
    topic: str
    status: ResearchJobStatus
    sources: list[ResearchSourceResponse]
    report: str
    review: str
    approved: bool
    final_status: str
    revision_count: int
    max_revisions: int
    latest_score: int | float | None
    review_history: list[ReviewHistoryEntryResponse]
    source_validation: CitationValidationResponse | None
    created_at: str
    completed_at: str | None


class ResearchEvent(BaseModel):
    """Structured Server-Sent Event payload for live research progress."""

    id: int
    research_id: str
    event_type: str
    timestamp: str
    status: ResearchJobStatus
    message: str
    metadata: dict[str, Any] = Field(default_factory=dict)
