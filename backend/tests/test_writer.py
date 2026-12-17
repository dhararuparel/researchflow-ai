"""Unit tests for the Writer agent."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.agents import AgentExecutionError
from app.agents.writer import run_writer
from app.config import Settings
from app.graph.state import AgentState


def _make_settings() -> Settings:
    return Settings(
        google_api_key="fake-google-secret-9999",
        tavily_api_key="fake-tavily-key",
        llm_model="gemini-2.5-flash",
    )


def test_writer_produces_report_from_supplied_sources() -> None:
    """Writer should pass topic and retrieved sources to Gemini and return report text."""
    mock_llm = MagicMock()
    mock_llm.invoke.return_value = SimpleNamespace(
        content=(
            "## Executive Summary\nSummary here.\n\n"
            "## Introduction\nIntro here.\n\n"
            "## Key Findings\n- Finding ([Example](https://example.com/1)).\n\n"
            "## Detailed Analysis\nAnalysis here.\n\n"
            "## Challenges and Limitations\nLimitations here.\n\n"
            "## Conclusion\nConclusion here.\n\n"
            "## References\n- Example: https://example.com/1\n"
        )
    )

    state: AgentState = {
        "topic": "Solid-state batteries",
        "sources": [
            {
                "title": "Solid-State Battery Overview",
                "url": "https://example.com/1",
                "content": "Solid electrolytes improve energy density and safety.",
                "score": 0.92,
            }
        ],
        "report": "",
        "review": "",
        "approved": False,
    }

    result = run_writer(state, _make_settings(), llm=mock_llm)

    mock_llm.invoke.assert_called_once()
    sent_messages = mock_llm.invoke.call_args[0][0]
    assert "Solid-state batteries" in sent_messages[1].content
    assert "https://example.com/1" in sent_messages[1].content
    assert "## Executive Summary" in result["report"]
    assert "## References" in result["report"]


def test_writer_handles_empty_sources_with_insufficient_evidence() -> None:
    """Writer should produce an insufficient-evidence report without calling the LLM."""
    mock_llm = MagicMock()
    state: AgentState = {
        "topic": "Unknown topic",
        "sources": [],
        "report": "",
        "review": "",
        "approved": False,
    }

    result = run_writer(state, _make_settings(), llm=mock_llm)

    mock_llm.invoke.assert_not_called()
    report = result["report"]
    assert "Insufficient evidence" in report
    for heading in (
        "## Executive Summary",
        "## Introduction",
        "## Key Findings",
        "## Detailed Analysis",
        "## Challenges and Limitations",
        "## Conclusion",
        "## References",
    ):
        assert heading in report


def test_writer_sanitizes_api_errors() -> None:
    """Writer should wrap LLM errors and redact API keys."""
    settings = _make_settings()
    mock_llm = MagicMock()
    mock_llm.invoke.side_effect = RuntimeError(
        f"API error with key={settings.google_api_key}"
    )

    state: AgentState = {
        "topic": "AI safety",
        "sources": [
            {
                "title": "Safety Paper",
                "url": "https://example.com/safety",
                "content": "Alignment research focuses on robustness.",
                "score": 0.88,
            }
        ],
        "report": "",
        "review": "",
        "approved": False,
    }

    with pytest.raises(AgentExecutionError) as exc_info:
        run_writer(state, settings, llm=mock_llm)

    assert settings.google_api_key not in str(exc_info.value)


def test_writer_revision_mode_uses_feedback_and_preserves_topic_and_sources() -> None:
    """Writer should revise existing report using feedback while keeping topic and sources."""
    mock_llm = MagicMock()
    mock_llm.invoke.return_value = SimpleNamespace(
        content="## Executive Summary\nRevised grounded report (https://example.com/1)."
    )

    state: AgentState = {
        "topic": "Solid-state batteries",
        "sources": [
            {
                "title": "Solid-State Battery Overview",
                "url": "https://example.com/1",
                "content": "Solid electrolytes improve energy density and safety.",
                "score": 0.92,
            }
        ],
        "report": "## Executive Summary\nInitial draft lacking citation.",
        "review": "Needs citation.",
        "approved": False,
        "revision_count": 0,
        "revision_feedback": "Add inline URL https://example.com/1 and References section.",
    }

    result = run_writer(state, _make_settings(), llm=mock_llm)

    mock_llm.invoke.assert_called_once()
    sent_messages = mock_llm.invoke.call_args[0][0]
    human_content = sent_messages[1].content
    assert "Solid-state batteries" in human_content
    assert "https://example.com/1" in human_content
    assert "Initial draft lacking citation." in human_content
    assert "Add inline URL https://example.com/1" in human_content
    assert result["revision_count"] == 1
    assert "Revised grounded report" in result["report"]
