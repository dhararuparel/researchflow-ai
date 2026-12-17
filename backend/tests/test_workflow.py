"""Integration tests for LangGraph workflow execution and configuration validation."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from langgraph.graph import END

from app.config import ConfigError, DEFAULT_LLM_MODEL, Settings, load_settings
from app.graph.workflow import (
    build_workflow,
    create_initial_state,
    route_after_review,
    run_research_workflow,
)


def test_missing_api_configuration_raises_clear_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Missing GOOGLE_API_KEY or TAVILY_API_KEY should raise ConfigError listing both."""
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)

    with pytest.raises(ConfigError) as exc_info:
        load_settings(load_env=False)

    message = str(exc_info.value)
    assert "GOOGLE_API_KEY" in message
    assert "TAVILY_API_KEY" in message


def test_configuration_uses_default_and_custom_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Settings should default LLM_MODEL to gemini-2.5-flash and respect overrides."""
    monkeypatch.setenv("GOOGLE_API_KEY", "test-google")
    monkeypatch.setenv("TAVILY_API_KEY", "test-tavily")
    monkeypatch.delenv("LLM_MODEL", raising=False)

    default_settings = load_settings(load_env=False)
    assert default_settings.llm_model == DEFAULT_LLM_MODEL
    assert "test-google" not in repr(default_settings)
    assert "test-tavily" not in repr(default_settings)

    monkeypatch.setenv("LLM_MODEL", "gemini-2.5-pro")
    custom_settings = load_settings(load_env=False)
    assert custom_settings.llm_model == "gemini-2.5-pro"


def test_workflow_executes_three_agents_in_order() -> None:
    """Workflow should compile and run Researcher -> Writer -> Reviewer sequentially."""
    execution_order: list[str] = []

    mock_tavily = MagicMock()

    def _tavily_search(**kwargs):
        execution_order.append("researcher")
        return {
            "results": [
                {
                    "title": "Fusion Progress 2026",
                    "url": "https://example.com/fusion",
                    "content": "Recent tokamak experiments improved plasma confinement.",
                    "score": 0.91,
                }
            ]
        }

    mock_tavily.search.side_effect = _tavily_search

    mock_writer_llm = MagicMock()

    def _writer_invoke(messages):
        execution_order.append("writer")
        return SimpleNamespace(
            content=(
                "## Executive Summary\nTokamak experiments improved confinement "
                "([Fusion Progress 2026](https://example.com/fusion)).\n\n"
                "## Introduction\nOverview of fusion.\n\n"
                "## Key Findings\n- Confinement improved (https://example.com/fusion).\n\n"
                "## Detailed Analysis\nDetails based on retrieved source.\n\n"
                "## Challenges and Limitations\nOnly one source retrieved.\n\n"
                "## Conclusion\nProgress continues.\n\n"
                "## References\n- Fusion Progress 2026: https://example.com/fusion"
            )
        )

    mock_writer_llm.invoke.side_effect = _writer_invoke

    mock_reviewer_llm = MagicMock()

    def _reviewer_invoke(messages):
        execution_order.append("reviewer")
        return SimpleNamespace(
            content=json.dumps(
                {
                    "score": 8.0,
                    "status": "APPROVED",
                    "criteria_summary": {
                        "factual_consistency": "Consistent with source snippet.",
                        "citation_coverage": "URL included.",
                        "relevance": "Relevant to nuclear fusion.",
                        "completeness": "All required sections present.",
                        "clarity": "Clear structure.",
                        "unsupported_claims": "None.",
                    },
                    "strengths": ["Good citation placement."],
                    "weaknesses": ["Single source only."],
                    "suggested_improvements": ["Add more sources when available."],
                }
            )
        )

    mock_reviewer_llm.invoke.side_effect = _reviewer_invoke

    settings = Settings(
        google_api_key="test-google",
        tavily_api_key="test-tavily",
        llm_model="gemini-2.5-flash",
    )
    workflow = build_workflow(
        settings,
        tavily_client=mock_tavily,
        writer_llm=mock_writer_llm,
        reviewer_llm=mock_reviewer_llm,
    )

    final_state = workflow.invoke(create_initial_state("Nuclear fusion energy"))

    assert execution_order == ["researcher", "writer", "reviewer"]
    assert final_state["topic"] == "Nuclear fusion energy"
    assert len(final_state["sources"]) == 1
    assert "Fusion Progress 2026" in final_state["report"]
    assert "Approval Status: APPROVED" in final_state["review"]
    assert final_state["approved"] is True
    assert final_state["revision_count"] == 0
    assert final_state["final_status"] == "APPROVED"
    assert len(final_state["review_history"]) == 1


def test_route_after_review_selects_expected_node() -> None:
    """Conditional routing should stop on approval or when revision limit is reached."""
    assert route_after_review({"approved": True, "revision_count": 0, "max_revisions": 2}) == END
    assert route_after_review({"approved": False, "revision_count": 0, "max_revisions": 2}) == "writer"
    assert route_after_review({"approved": False, "revision_count": 1, "max_revisions": 2}) == "writer"
    assert route_after_review({"approved": False, "revision_count": 2, "max_revisions": 2}) == END
    assert route_after_review({"approved": False, "revision_count": 3, "max_revisions": 2}) == END


def test_workflow_revises_once_and_terminates_on_approval() -> None:
    """Rejected initial report should route feedback to Writer and finish when rev 1 passes."""
    execution_order: list[str] = []
    writer_prompts: list[str] = []

    mock_tavily = MagicMock()

    def _tavily_search(**kwargs):
        execution_order.append("researcher")
        return {
            "results": [
                {
                    "title": "Grid Storage 2026",
                    "url": "https://example.com/grid",
                    "content": "Sodium-ion batteries cut stationary storage material costs.",
                    "score": 0.9,
                }
            ]
        }

    mock_tavily.search.side_effect = _tavily_search

    mock_writer_llm = MagicMock()

    def _writer_invoke(messages):
        execution_order.append("writer")
        writer_prompts.append(messages[1].content)
        if len(writer_prompts) == 1:
            return SimpleNamespace(content="## Executive Summary\nDraft without citations.")
        return SimpleNamespace(
            content=(
                "## Executive Summary\nSodium-ion cuts costs (https://example.com/grid).\n\n"
                "## References\n- https://example.com/grid"
            )
        )

    mock_writer_llm.invoke.side_effect = _writer_invoke

    mock_reviewer_llm = MagicMock()
    review_calls = 0

    def _reviewer_invoke(messages):
        nonlocal review_calls
        review_calls += 1
        execution_order.append("reviewer")
        if review_calls == 1:
            return SimpleNamespace(
                content=json.dumps(
                    {
                        "score": 5,
                        "factual_consistency": "Needs grounding.",
                        "citation_coverage": "Missing URLs.",
                        "relevance": "Relevant.",
                        "completeness": "Missing References section.",
                        "clarity": "Clear.",
                        "unsupported_claims": "None.",
                        "has_significant_unsupported_claims": False,
                        "strengths": ["Concise."],
                        "weaknesses": ["Missing URLs and References."],
                        "suggested_improvements": ["Cite https://example.com/grid."],
                        "decision": "NEEDS_REVISION",
                        "revision_feedback": "Add inline URL https://example.com/grid and ## References.",
                    }
                )
            )
        return SimpleNamespace(
            content=json.dumps(
                {
                    "score": 9,
                    "factual_consistency": "Grounded.",
                    "citation_coverage": "Complete.",
                    "relevance": "Relevant.",
                    "completeness": "Complete.",
                    "clarity": "Clear.",
                    "unsupported_claims": "None.",
                    "has_significant_unsupported_claims": False,
                    "strengths": ["Properly cited."],
                    "weaknesses": [],
                    "suggested_improvements": [],
                    "decision": "APPROVED",
                    "revision_feedback": "Approved after revision.",
                }
            )
        )

    mock_reviewer_llm.invoke.side_effect = _reviewer_invoke

    settings = Settings(
        google_api_key="test-google",
        tavily_api_key="test-tavily",
        llm_model="gemini-2.5-flash",
    )
    workflow = build_workflow(
        settings,
        tavily_client=mock_tavily,
        writer_llm=mock_writer_llm,
        reviewer_llm=mock_reviewer_llm,
    )

    final_state = workflow.invoke(create_initial_state("Sodium-ion grid storage"))

    assert execution_order == ["researcher", "writer", "reviewer", "writer", "reviewer"]
    assert final_state["revision_count"] == 1
    assert final_state["approved"] is True
    assert final_state["final_status"] == "APPROVED"
    assert len(final_state["review_history"]) == 2
    assert final_state["review_history"][0]["decision"] == "NEEDS_REVISION"
    assert final_state["review_history"][1]["decision"] == "APPROVED"
    assert "Add inline URL https://example.com/grid" in writer_prompts[1]
    assert "Sodium-ion grid storage" in writer_prompts[1]
    assert "https://example.com/grid" in writer_prompts[1]


def test_workflow_stops_after_two_rejected_revisions() -> None:
    """Workflow must cap revisions at two and finish with NEEDS_REVISION."""
    execution_order: list[str] = []

    mock_tavily = MagicMock()
    mock_tavily.search.side_effect = lambda **kwargs: (
        execution_order.append("researcher")
        or {
            "results": [
                {
                    "title": "Topic Source",
                    "url": "https://example.com/topic",
                    "content": "Verified snippet.",
                    "score": 0.88,
                }
            ]
        }
    )

    writer_calls = 0
    mock_writer_llm = MagicMock()

    def _writer_invoke(messages):
        nonlocal writer_calls
        writer_calls += 1
        execution_order.append("writer")
        return SimpleNamespace(
            content=f"## Executive Summary\nReport version {writer_calls} (https://example.com/topic)."
        )

    mock_writer_llm.invoke.side_effect = _writer_invoke

    reviewer_calls = 0
    mock_reviewer_llm = MagicMock()

    def _reviewer_invoke(messages):
        nonlocal reviewer_calls
        reviewer_calls += 1
        execution_order.append("reviewer")
        return SimpleNamespace(
            content=json.dumps(
                {
                    "score": 5,
                    "factual_consistency": "Needs work.",
                    "citation_coverage": "Partial.",
                    "relevance": "Relevant.",
                    "completeness": "Incomplete.",
                    "clarity": "Readable.",
                    "unsupported_claims": "Minor unsupported claim.",
                    "has_significant_unsupported_claims": True,
                    "strengths": ["On topic."],
                    "weaknesses": [f"Revision pass {reviewer_calls} still incomplete."],
                    "suggested_improvements": ["Remove unsupported claims."],
                    "decision": "NEEDS_REVISION",
                    "revision_feedback": f"Feedback round {reviewer_calls}.",
                }
            )
        )

    mock_reviewer_llm.invoke.side_effect = _reviewer_invoke

    settings = Settings(
        google_api_key="test-google",
        tavily_api_key="test-tavily",
        llm_model="gemini-2.5-flash",
    )
    workflow = build_workflow(
        settings,
        tavily_client=mock_tavily,
        writer_llm=mock_writer_llm,
        reviewer_llm=mock_reviewer_llm,
    )

    final_state = workflow.invoke(create_initial_state("Bounded revision test"))

    assert execution_order == [
        "researcher",
        "writer",
        "reviewer",
        "writer",
        "reviewer",
        "writer",
        "reviewer",
    ]
    assert final_state["revision_count"] == 2
    assert final_state["revision_count"] <= final_state["max_revisions"]
    assert final_state["approved"] is False
    assert final_state["final_status"] == "NEEDS_REVISION"
    assert "Report version 3" in final_state["report"]
    assert "Feedback round 3" in final_state["review"]
    assert len(final_state["review_history"]) == 3
    assert [entry["revision_number"] for entry in final_state["review_history"]] == [0, 1, 2]


def test_route_after_review_enforces_hard_ceiling_and_programmatic_helper() -> None:
    """Routing enforces max 2 revisions even if state specifies higher, and programmatic helper works."""
    assert route_after_review({"approved": False, "revision_count": 2, "max_revisions": 99}) == END

    with pytest.raises(ValueError):
        run_research_workflow("   ", settings=Settings(google_api_key="x", tavily_api_key="y"))

    mock_tavily = MagicMock()
    mock_tavily.search.return_value = {"results": []}
    mock_reviewer = MagicMock()
    mock_reviewer.invoke.return_value = SimpleNamespace(
        content=json.dumps(
            {
                "score": 2,
                "factual_consistency": "Insufficient evidence.",
                "citation_coverage": "None.",
                "relevance": "On topic.",
                "completeness": "Notes insufficient evidence.",
                "clarity": "Clear.",
                "unsupported_claims": "None.",
                "has_significant_unsupported_claims": False,
                "strengths": ["Honest about missing evidence."],
                "weaknesses": ["No retrieved sources."],
                "suggested_improvements": ["Refine search query."],
                "decision": "NEEDS_REVISION",
                "revision_feedback": "Cannot verify without retrieved sources.",
            }
        )
    )

    result = run_research_workflow(
        "Empty search programmatic check",
        settings=Settings(google_api_key="x", tavily_api_key="y"),
        max_revisions=0,
        tavily_client=mock_tavily,
        reviewer_llm=mock_reviewer,
    )
    assert result["final_status"] == "NEEDS_REVISION"
    assert result["approved"] is False
    assert result["revision_count"] == 0
