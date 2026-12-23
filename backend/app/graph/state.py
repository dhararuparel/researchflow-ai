"""Shared LangGraph state definition for ResearchFlow AI."""

from __future__ import annotations

from typing import Any, NotRequired, TypedDict


class AgentState(TypedDict):
    """Shared state passed across Researcher, Writer, and Reviewer nodes."""

    topic: str
    sources: list[dict[str, Any]]
    report: str
    review: str
    approved: bool
    revision_count: NotRequired[int]
    max_revisions: NotRequired[int]
    revision_feedback: NotRequired[str]
    final_status: NotRequired[str]
    review_status: NotRequired[str]
    review_history: NotRequired[list[dict[str, Any]]]
    source_validation: NotRequired[dict[str, Any]]
