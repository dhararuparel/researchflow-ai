"""Search tools and structured source models for ResearchFlow AI."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field
from tavily import TavilyClient

from app.tools.validation import (
    CITATION_DISCLAIMER,
    CitationValidationResult,
    SourceValidationResult,
    analyze_report_citations,
    is_valid_http_url,
    validate_sources,
)

__all__ = [
    "CITATION_DISCLAIMER",
    "CitationValidationResult",
    "ResearchSource",
    "SourceValidationResult",
    "TavilySearchError",
    "analyze_report_citations",
    "is_valid_http_url",
    "search_tavily",
    "validate_sources",
]


class TavilySearchError(RuntimeError):
    """Raised when a Tavily web search request fails."""


class ResearchSource(BaseModel):
    """Structured web search result returned by the Researcher agent."""

    title: str = Field(default="Untitled Source")
    url: str = Field(default="")
    content: str = Field(default="")
    score: float = Field(default=0.0)


def search_tavily(
    query: str,
    api_key: str,
    *,
    max_results: int = 5,
    client: Any | None = None,
) -> list[dict[str, Any]]:
    """Search the web via Tavily and return normalized source dictionaries.

    Args:
        query: Search query derived from the user's research topic.
        api_key: Tavily API key.
        max_results: Maximum number of results to retrieve (capped at 5 by default).
        client: Optional pre-constructed Tavily client (useful for dependency injection/testing).

    Returns:
        List of structured source dictionaries containing title, url, content, and score.

    Raises:
        TavilySearchError: If the query is invalid or the Tavily API call fails.
    """
    cleaned_query = query.strip()
    if not cleaned_query:
        raise TavilySearchError("Research topic cannot be empty.")

    try:
        tavily_client = client or TavilyClient(api_key=api_key)
        response = tavily_client.search(
            query=cleaned_query,
            max_results=max_results,
            search_depth="basic",
        )
    except Exception as exc:
        raise TavilySearchError(
            "Web search failed while querying Tavily. Please check your network "
            "connection and TAVILY_API_KEY configuration."
        ) from exc

    if not isinstance(response, dict):
        return []

    raw_results = response.get("results") or []
    if not isinstance(raw_results, list):
        return []

    sources: list[dict[str, Any]] = []
    for item in raw_results[:max_results]:
        if not isinstance(item, dict):
            continue

        raw_score = item.get("score", 0.0)
        try:
            score = float(raw_score) if raw_score is not None else 0.0
        except (TypeError, ValueError):
            score = 0.0

        source = ResearchSource(
            title=str(item.get("title") or "Untitled Source").strip() or "Untitled Source",
            url=str(item.get("url") or "").strip(),
            content=str(item.get("content") or "").strip(),
            score=score,
        )
        sources.append(source.model_dump())

    return sources
