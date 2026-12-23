"""Tests for transient Gemini 503/429 exponential backoff and REVIEW_FAILED handling."""

from __future__ import annotations

import json
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

from fastapi.testclient import TestClient
import jwt
import pytest

from app.agents import AgentExecutionError, TransientLLMError, invoke_llm_with_retry
from app.agents.reviewer import run_reviewer
from app.agents.writer import run_writer
from app.api.main import create_app
from app.config import Settings
from app.graph.state import AgentState
from app.graph.workflow import build_workflow, create_initial_state, route_after_review
from langgraph.graph import END

TEST_SECRET = "retry-test-jwt-secret-key-32-bytes!!"
USER_A = "11111111-1111-4111-8111-111111111111"


class _FakeAPIError(Exception):
    def __init__(self, message: str, code: int) -> None:
        super().__init__(message)
        self.code = code


def _settings() -> Settings:
    return Settings(
        google_api_key="super-secret-google-key-abc",
        tavily_api_key="super-secret-tavily-key-xyz",
        llm_model="gemini-2.5-flash",
        supabase_url="https://proj.supabase.co",
        supabase_jwt_secret=TEST_SECRET,
        supabase_jwt_audience="authenticated",
    )


def _sample_state() -> AgentState:
    return {
        "topic": "Sodium-ion grid batteries",
        "sources": [
            {
                "title": "Battery Research",
                "url": "https://example.com/battery",
                "content": "Sodium-ion cells reduce lithium dependence.",
                "score": 0.91,
            }
        ],
        "report": (
            "## Executive Summary\n"
            "Sodium-ion cells reduce lithium dependence (https://example.com/battery).\n\n"
            "## References\n"
            "- https://example.com/battery"
        ),
        "review": "",
        "approved": False,
        "revision_count": 0,
        "max_revisions": 2,
        "review_history": [],
    }


def test_successful_retry_after_transient_503_and_429_with_exponential_backoff() -> None:
    """Transient 503/429 errors should retry with 1s, 2s backoff and succeed within 3 attempts."""
    sleep_calls: list[float] = []
    mock_llm = MagicMock()
    mock_llm.invoke.side_effect = [
        _FakeAPIError("503 UNAVAILABLE: high demand", 503),
        _FakeAPIError("429 RESOURCE_EXHAUSTED: rate limit", 429),
        SimpleNamespace(
            content=json.dumps(
                {
                    "score": 9,
                    "factual_consistency": "Matches snippet.",
                    "citation_coverage": "Complete.",
                    "relevance": "On topic.",
                    "completeness": "Complete.",
                    "clarity": "Clear.",
                    "unsupported_claims": "None.",
                    "has_significant_unsupported_claims": False,
                    "strengths": ["Clear grounding."],
                    "weaknesses": [],
                    "suggested_improvements": [],
                    "decision": "APPROVED",
                    "revision_feedback": "Approved.",
                }
            )
        ),
    ]

    result = run_reviewer(
        _sample_state(),
        _settings(),
        llm=mock_llm,
        sleep_fn=sleep_calls.append,
    )

    assert mock_llm.invoke.call_count == 3
    assert len(sleep_calls) == 2
    assert 1.0 <= sleep_calls[0] <= 1.25
    assert 2.0 <= sleep_calls[1] <= 2.5
    assert result["approved"] is True
    assert result["final_status"] == "APPROVED"
    assert result["review_status"] == "APPROVED"


def test_permanent_errors_are_not_retried_and_redact_secrets() -> None:
    """Invalid API key (401/403) and malformed request (400) must fail immediately on attempt 1."""
    settings = _settings()
    for code, msg in (
        (401, f"401 Unauthorized: invalid key {settings.google_api_key}"),
        (400, "400 Bad Request: malformed prompt payload"),
        (403, "403 Permission Denied"),
    ):
        sleep_calls: list[float] = []
        mock_llm = MagicMock()
        mock_llm.invoke.side_effect = _FakeAPIError(msg, code)

        with pytest.raises(AgentExecutionError) as exc_info:
            invoke_llm_with_retry(
                mock_llm,
                [],
                settings,
                "Reviewer",
                sleep_fn=sleep_calls.append,
            )

        assert not isinstance(exc_info.value, TransientLLMError)
        assert mock_llm.invoke.call_count == 1
        assert sleep_calls == []
        assert settings.google_api_key not in str(exc_info.value)


def test_writer_exhausts_transient_retries_at_three_attempts() -> None:
    """Writer should stop after 3 attempts on persistent 503 errors."""
    sleep_calls: list[float] = []
    mock_llm = MagicMock()
    mock_llm.invoke.side_effect = _FakeAPIError("503 UNAVAILABLE", 503)

    with pytest.raises(TransientLLMError):
        run_writer(
            _sample_state(),
            _settings(),
            llm=mock_llm,
            sleep_fn=sleep_calls.append,
        )

    assert mock_llm.invoke.call_count == 3
    assert len(sleep_calls) == 2
    assert 1.0 <= sleep_calls[0] <= 1.25
    assert 2.0 <= sleep_calls[1] <= 2.5


def test_retry_after_header_and_max_total_retry_duration_budget() -> None:
    """Retry-After should be honored up to max_delay, and exhausted budget stops retries."""
    class _RateLimitWithHeader(Exception):
        def __init__(self, message: str, retry_after: str) -> None:
            super().__init__(message)
            self.code = 429
            self.response = SimpleNamespace(headers={"Retry-After": retry_after})

    sleep_calls: list[float] = []
    mock_llm = MagicMock()
    mock_llm.invoke.side_effect = [
        _RateLimitWithHeader("429 Too Many Requests", "4.5"),
        SimpleNamespace(content="Recovered response"),
    ]

    result = invoke_llm_with_retry(
        mock_llm,
        [],
        _settings(),
        "Writer",
        max_delay=10.0,
        max_total_retry_seconds=12.0,
        sleep_fn=sleep_calls.append,
    )
    assert result.content == "Recovered response"
    assert sleep_calls == [4.5]

    # Budget exhaustion stops early even if max_attempts > 1
    clock = iter([0.0, 6.0])
    sleep_calls_budget: list[float] = []
    failing_llm = MagicMock()
    failing_llm.invoke.side_effect = _FakeAPIError("503 UNAVAILABLE", 503)

    with pytest.raises(TransientLLMError):
        invoke_llm_with_retry(
            failing_llm,
            [],
            _settings(),
            "Writer",
            max_attempts=5,
            max_total_retry_seconds=5.0,
            jitter_fn=lambda _d: 0.0,
            sleep_fn=sleep_calls_budget.append,
            monotonic_fn=lambda: next(clock, 10.0),
        )
    assert failing_llm.invoke.call_count == 1
    assert sleep_calls_budget == []


def test_reviewer_exhausted_retries_preserves_report_and_marks_review_failed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exhausted Reviewer 503 retries must preserve Writer report, mark REVIEW_FAILED, and stop."""
    monkeypatch.setattr(time, "sleep", lambda _secs: None)

    mock_tavily = MagicMock()
    mock_tavily.search.return_value = {
        "results": [
            {
                "title": "Battery Research",
                "url": "https://example.com/battery",
                "content": "Sodium-ion cells reduce lithium dependence.",
                "score": 0.91,
            }
        ]
    }

    generated_report = (
        "## Executive Summary\n"
        "Preserved Writer report (https://example.com/battery).\n\n"
        "## References\n"
        "- https://example.com/battery"
    )
    mock_writer = MagicMock()
    mock_writer.invoke.return_value = SimpleNamespace(content=generated_report)

    mock_reviewer = MagicMock()
    mock_reviewer.invoke.side_effect = _FakeAPIError("503 UNAVAILABLE: high demand", 503)

    workflow = build_workflow(
        _settings(),
        tavily_client=mock_tavily,
        writer_llm=mock_writer,
        reviewer_llm=mock_reviewer,
    )

    final_state = workflow.invoke(create_initial_state("Sodium-ion grid batteries"))

    assert mock_writer.invoke.call_count == 1
    assert mock_reviewer.invoke.call_count == 3
    assert final_state["report"] == generated_report
    assert final_state["approved"] is False
    assert final_state["final_status"] == "REVIEW_FAILED"
    assert final_state["review_status"] == "REVIEW_FAILED"
    assert final_state["revision_count"] == 0
    assert "REVIEW_FAILED" in final_state["review"]
    assert final_state["review_history"][-1]["decision"] == "REVIEW_FAILED"
    assert route_after_review(final_state) == END


def test_workflow_never_exceeds_two_revisions_when_reviewer_fails_after_revisions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If Reviewer hits 503 after 2 content revisions, workflow stops cleanly at revision_count=2."""
    monkeypatch.setattr(time, "sleep", lambda _secs: None)

    mock_tavily = MagicMock()
    mock_tavily.search.return_value = {
        "results": [
            {
                "title": "Source",
                "url": "https://example.com/s",
                "content": "Evidence.",
                "score": 0.9,
            }
        ]
    }
    mock_writer = MagicMock()
    mock_writer.invoke.side_effect = [
        SimpleNamespace(content="## Executive Summary\nDraft 0 (https://example.com/s).\n\n## References\n- https://example.com/s"),
        SimpleNamespace(content="## Executive Summary\nDraft 1 (https://example.com/s).\n\n## References\n- https://example.com/s"),
        SimpleNamespace(content="## Executive Summary\nDraft 2 (https://example.com/s).\n\n## References\n- https://example.com/s"),
    ]

    reject_payload = json.dumps(
        {
            "score": 5,
            "factual_consistency": "Needs more detail.",
            "citation_coverage": "OK.",
            "relevance": "OK.",
            "completeness": "Needs work.",
            "clarity": "OK.",
            "unsupported_claims": "None.",
            "has_significant_unsupported_claims": False,
            "strengths": ["Grounded."],
            "weaknesses": ["Too brief."],
            "suggested_improvements": ["Expand details."],
            "decision": "NEEDS_REVISION",
            "revision_feedback": "Expand details.",
        }
    )
    mock_reviewer = MagicMock()
    mock_reviewer.invoke.side_effect = [
        SimpleNamespace(content=reject_payload),
        SimpleNamespace(content=reject_payload),
        _FakeAPIError("503 UNAVAILABLE", 503),
        _FakeAPIError("503 UNAVAILABLE", 503),
        _FakeAPIError("503 UNAVAILABLE", 503),
    ]

    workflow = build_workflow(
        _settings(),
        tavily_client=mock_tavily,
        writer_llm=mock_writer,
        reviewer_llm=mock_reviewer,
    )
    final_state = workflow.invoke(create_initial_state("Revision ceiling with 503"))

    assert mock_writer.invoke.call_count == 3
    assert final_state["revision_count"] == 2
    assert "Draft 2" in final_state["report"]
    assert final_state["approved"] is False
    assert final_state["final_status"] == "REVIEW_FAILED"
    assert len(final_state["review_history"]) == 3


def test_api_preserves_report_when_reviewer_retries_exhausted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """API /result should return the preserved Writer report with REVIEW_FAILED status."""
    real_sleep = time.sleep
    monkeypatch.setattr(time, "sleep", lambda _secs: None)

    def _workflow_factory(settings: Settings):
        mock_tavily = MagicMock()
        mock_tavily.search.return_value = {
            "results": [
                {
                    "title": "API Source",
                    "url": "https://example.com/api",
                    "content": "Evidence snippet.",
                    "score": 0.9,
                }
            ]
        }
        mock_writer = MagicMock()
        mock_writer.invoke.return_value = SimpleNamespace(
            content="## Executive Summary\nPreserved API report (https://example.com/api).\n\n## References\n- https://example.com/api"
        )
        mock_reviewer = MagicMock()
        mock_reviewer.invoke.side_effect = _FakeAPIError("503 UNAVAILABLE", 503)
        return build_workflow(
            settings,
            tavily_client=mock_tavily,
            writer_llm=mock_writer,
            reviewer_llm=mock_reviewer,
        )

    app = create_app(settings_loader=_settings, workflow_factory=_workflow_factory)
    token = jwt.encode(
        {
            "sub": USER_A,
            "email": "a@example.com",
            "aud": "authenticated",
            "iss": "https://proj.supabase.co/auth/v1",
            "exp": int(time.time()) + 3600,
        },
        TEST_SECRET,
        algorithm="HS256",
    )
    headers = {"Authorization": f"Bearer {token}"}

    with TestClient(app) as client:
        res = client.post("/api/research", json={"topic": "API retry resilience"}, headers=headers)
        assert res.status_code == 202
        research_id = res.json()["research_id"]

        for _ in range(200):
            st = client.get(f"/api/research/{research_id}/status", headers=headers).json()
            if st["status"] in {"completed", "failed"}:
                break
            real_sleep(0.02)

        assert st["status"] == "completed"
        assert st["agent_states"]["writer"] == "completed"
        assert st["agent_states"]["reviewer"] == "failed"
        assert st["final_status"] == "REVIEW_FAILED"

        result_res = client.get(f"/api/research/{research_id}/result", headers=headers)
        assert result_res.status_code == 200
        body = result_res.json()
        assert body["approved"] is False
        assert body["final_status"] == "REVIEW_FAILED"
        assert "Preserved API report" in body["report"]
        assert "REVIEW_FAILED" in body["review"]
