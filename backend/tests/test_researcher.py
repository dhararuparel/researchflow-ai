"""Unit tests for the Researcher agent and Tavily search tool."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from app.agents.researcher import MAX_SEARCH_RESULTS, run_researcher
from app.config import Settings
from app.graph.workflow import create_initial_state
from app.tools import TavilySearchError


def _make_settings() -> Settings:
    return Settings(
        google_api_key="fake-google-key",
        tavily_api_key="fake-tavily-secret-1234",
        llm_model="gemini-2.5-flash",
    )


def test_researcher_returns_structured_sources() -> None:
    """Researcher should normalize up to 5 Tavily results into structured source dicts."""
    mock_client = MagicMock()
    mock_client.search.return_value = {
        "results": [
            {
                "title": f"Article {i}",
                "url": f"https://example.com/article-{i}",
                "content": f"Evidence snippet {i}.",
                "score": 0.9 - i * 0.05,
            }
            for i in range(1, 7)
        ]
    }

    state = create_initial_state("Renewable energy grid storage")
    result = run_researcher(state, _make_settings(), tavily_client=mock_client)

    mock_client.search.assert_called_once_with(
        query="Renewable energy grid storage",
        max_results=MAX_SEARCH_RESULTS,
        search_depth="basic",
    )
    sources = result["sources"]
    assert len(sources) == 5
    assert sources[0] == {
        "title": "Article 1",
        "url": "https://example.com/article-1",
        "content": "Evidence snippet 1.",
        "score": 0.85,
    }


def test_researcher_handles_empty_results() -> None:
    """Researcher should return an empty list when Tavily returns no results."""
    mock_client = MagicMock()
    mock_client.search.return_value = {"results": []}

    state = create_initial_state("Obscure non-existent topic")
    result = run_researcher(state, _make_settings(), tavily_client=mock_client)

    assert result == {"sources": []}


def test_researcher_handles_api_error_without_leaking_key() -> None:
    """Researcher should raise TavilySearchError without exposing API keys."""
    settings = _make_settings()
    mock_client = MagicMock()
    mock_client.search.side_effect = RuntimeError(
        f"401 Unauthorized for key {settings.tavily_api_key}"
    )

    state = create_initial_state("Quantum computing")
    with pytest.raises(TavilySearchError) as exc_info:
        run_researcher(state, settings, tavily_client=mock_client)

    assert settings.tavily_api_key not in str(exc_info.value)
