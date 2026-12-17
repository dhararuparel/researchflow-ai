"""Unit tests for the Reviewer agent."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.agents import AgentExecutionError
from app.agents.reviewer import REVIEWER_DISCLAIMER, run_reviewer
from app.config import Settings
from app.graph.state import AgentState


def _make_settings() -> Settings:
    return Settings(
        google_api_key="fake-google-key",
        tavily_api_key="fake-tavily-key",
        llm_model="gemini-2.5-flash",
    )


def _sample_state() -> AgentState:
    return {
        "topic": "CRISPR gene editing",
        "sources": [
            {
                "title": "CRISPR Review",
                "url": "https://example.com/crispr",
                "content": "CRISPR-Cas9 enables targeted DNA modifications.",
                "score": 0.95,
            }
        ],
        "report": "## Executive Summary\nCRISPR-Cas9 enables targeted DNA edits (https://example.com/crispr).",
        "review": "",
        "approved": False,
    }


def test_reviewer_returns_approved_feedback() -> None:
    """Reviewer should parse structured review JSON and return APPROVED status."""
    payload = {
        "score": 8.5,
        "status": "APPROVED",
        "criteria_summary": {
            "factual_consistency": "Claims match the retrieved snippet.",
            "citation_coverage": "Source URL is cited.",
            "relevance": "Directly addresses CRISPR gene editing.",
            "completeness": "Covers core points concisely.",
            "clarity": "Clear and readable.",
            "unsupported_claims": "None identified.",
        },
        "strengths": ["Accurate grounding in source evidence."],
        "weaknesses": ["Limited source depth."],
        "suggested_improvements": ["Include additional peer-reviewed sources."],
    }
    mock_llm = MagicMock()
    mock_llm.invoke.return_value = SimpleNamespace(content=json.dumps(payload))

    result = run_reviewer(_sample_state(), _make_settings(), llm=mock_llm)

    assert result["approved"] is True
    assert "Approval Status: APPROVED" in result["review"]
    assert "Review Score: 8.5/10" in result["review"]
    assert "Strengths:" in result["review"]
    assert "Weaknesses:" in result["review"]
    assert "Suggested Improvements:" in result["review"]
    assert REVIEWER_DISCLAIMER in result["review"]


def test_reviewer_returns_needs_revision_status() -> None:
    """Reviewer should return approved=False when status is NEEDS_REVISION."""
    payload = {
        "score": 4,
        "status": "NEEDS_REVISION",
        "criteria_summary": {
            "factual_consistency": "Contains unverified figures.",
            "citation_coverage": "Missing citations.",
            "relevance": "On topic.",
            "completeness": "Missing Limitations section.",
            "clarity": "Readable.",
            "unsupported_claims": "Unverified percentage claim.",
        },
        "strengths": ["Clear introduction."],
        "weaknesses": ["Unsupported statistics."],
        "suggested_improvements": ["Remove unsupported claims and add URLs."],
    }
    mock_llm = MagicMock()
    mock_llm.invoke.return_value = SimpleNamespace(
        content=f"```json\n{json.dumps(payload)}\n```"
    )

    result = run_reviewer(_sample_state(), _make_settings(), llm=mock_llm)

    assert result["approved"] is False
    assert "Approval Status: NEEDS_REVISION" in result["review"]
    assert "Review Score: 4/10" in result["review"]


def test_reviewer_rejects_invalid_json() -> None:
    """Reviewer should raise AgentExecutionError if model output is not valid JSON."""
    mock_llm = MagicMock()
    mock_llm.invoke.return_value = SimpleNamespace(content="Not valid JSON output")

    with pytest.raises(AgentExecutionError):
        run_reviewer(_sample_state(), _make_settings(), llm=mock_llm)


def test_reviewer_tolerates_unescaped_newlines_and_list_criteria() -> None:
    """Reviewer should parse JSON with literal newlines in strings and list-valued criteria."""
    raw_json = (
        '{\n'
        '  "score": 9,\n'
        '  "status": "APPROVED",\n'
        '  "criteria_summary": {\n'
        '    "factual_consistency": "Matches retrieved sources.",\n'
        '    "citation_coverage": "Good URLs.",\n'
        '    "relevance": "On topic.",\n'
        '    "completeness": "Complete.",\n'
        '    "clarity": "Clear.",\n'
        '    "unsupported_claims": []\n'
        '  },\n'
        '  "strengths": ["Strong grounding\nacross sections"],\n'
        '  "weaknesses": [],\n'
        '  "suggested_improvements": []\n'
        '}'
    )
    mock_llm = MagicMock()
    mock_llm.invoke.return_value = SimpleNamespace(content=[{"type": "text", "text": raw_json}])

    result = run_reviewer(_sample_state(), _make_settings(), llm=mock_llm)

    assert result["approved"] is True
    assert "Review Score: 9/10" in result["review"]
    assert "Unsupported Claims: None identified" in result["review"]


def test_reviewer_rejects_high_score_when_unsupported_claims_or_unmatched_urls_exist() -> None:
    """High score alone must not approve if unsupported claims or unretrieved URLs exist."""
    payload = {
        "score": 9,
        "factual_consistency": "Contains unverified claim.",
        "citation_coverage": "Cites an unknown URL.",
        "relevance": "Relevant.",
        "completeness": "Complete.",
        "clarity": "Clear.",
        "unsupported_claims": "Invented statistic (99%).",
        "has_significant_unsupported_claims": True,
        "strengths": ["Readable structure."],
        "weaknesses": [],
        "suggested_improvements": [],
        "decision": "APPROVED",
        "revision_feedback": "",
    }
    mock_llm = MagicMock()
    mock_llm.invoke.return_value = SimpleNamespace(content=json.dumps(payload))

    state = _sample_state()
    state["report"] = (
        "## Executive Summary\n"
        "CRISPR edits DNA (https://example.com/crispr) and https://hallucinated.example.org/fake."
    )
    state["review_history"] = [{"revision_number": 0, "score": 4, "decision": "NEEDS_REVISION"}]
    state["revision_count"] = 1

    result = run_reviewer(state, _make_settings(), llm=mock_llm)

    assert result["approved"] is False
    assert result["final_status"] == "NEEDS_REVISION"
    assert "Significant unsupported claims" in result["revision_feedback"]
    assert "https://hallucinated.example.org/fake" in result["revision_feedback"]
    assert len(result["review_history"]) == 2
    assert result["review_history"][-1]["revision_number"] == 1
    assert result["review_history"][-1]["decision"] == "NEEDS_REVISION"
