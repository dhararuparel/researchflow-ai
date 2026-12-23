"""Tests for authenticated FastAPI endpoints, SSE streaming/replay, isolation, and CORS."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

from fastapi.testclient import TestClient
import jwt

from app.api.main import create_app
from app.config import ConfigError, Settings
from app.graph.workflow import build_workflow

TEST_JWT_SECRET = "test-super-secret-signing-key-32-bytes!"
USER_A_ID = "11111111-1111-4111-8111-111111111111"
USER_B_ID = "22222222-2222-4222-8222-222222222222"


def _test_settings() -> Settings:
    return Settings(
        google_api_key="test-google-secret-xyz",
        tavily_api_key="test-tavily-secret-xyz",
        llm_model="gemini-2.5-flash",
        supabase_url="https://demo.supabase.co",
        supabase_jwt_secret=TEST_JWT_SECRET,
        supabase_jwt_audience="authenticated",
    )


def _make_token(
    user_id: str = USER_A_ID,
    *,
    email: str = "alice@example.com",
    expires_delta: timedelta = timedelta(hours=1),
) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "email": email,
        "aud": "authenticated",
        "iss": "https://demo.supabase.co/auth/v1",
        "iat": int(now.timestamp()),
        "exp": int((now + expires_delta).timestamp()),
    }
    return jwt.encode(payload, TEST_JWT_SECRET, algorithm="HS256")


def _auth_headers(user_id: str = USER_A_ID, email: str = "alice@example.com") -> dict[str, str]:
    return {"Authorization": f"Bearer {_make_token(user_id=user_id, email=email)}"}


def _wait_for_terminal_status(
    client: TestClient,
    research_id: str,
    headers: dict[str, str],
    timeout: float = 5.0,
) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        res = client.get(f"/api/research/{research_id}/status", headers=headers)
        assert res.status_code == 200
        payload = res.json()
        if payload["status"] in {"completed", "failed", "cancelled", "interrupted"}:
            return payload
        time.sleep(0.02)
    raise AssertionError(f"Job {research_id} did not finish within {timeout}s")


def _parse_sse_frames(raw_text: str) -> list[dict]:
    frames: list[dict] = []
    for block in raw_text.strip().split("\n\n"):
        if not block.strip() or block.lstrip().startswith(":"):
            continue
        frame: dict = {}
        for line in block.splitlines():
            if line.startswith("id:"):
                frame["id"] = int(line[3:].strip())
            elif line.startswith("event:"):
                frame["event"] = line[6:].strip()
            elif line.startswith("data:"):
                frame["data"] = json.loads(line[5:].strip())
        if frame:
            frames.append(frame)
    return frames


def _make_mock_workflow(settings: Settings, *, revise_once: bool = False):
    mock_tavily = MagicMock()
    mock_tavily.search.side_effect = lambda query, **kwargs: {
        "results": [
            {
                "title": f"Source for {query}",
                "url": "https://example.com/source-1",
                "content": f"Verified evidence about {query}.",
                "score": 0.92,
            }
        ]
    }

    writer_calls = 0
    mock_writer = MagicMock()

    def _writer_invoke(messages):
        nonlocal writer_calls
        writer_calls += 1
        prompt_text = messages[1].content
        topic_line = prompt_text.splitlines()[0]
        return SimpleNamespace(
            content=(
                f"## Executive Summary\nReport v{writer_calls} for {topic_line} "
                "([Source](https://example.com/source-1)).\n\n"
                "## Introduction\nIntro.\n\n"
                "## Key Findings\n- Finding (https://example.com/source-1).\n\n"
                "## Detailed Analysis\nAnalysis.\n\n"
                "## Challenges and Limitations\nSingle source.\n\n"
                "## Conclusion\nDone.\n\n"
                "## References\n- https://example.com/source-1"
            )
        )

    mock_writer.invoke.side_effect = _writer_invoke

    reviewer_calls = 0
    mock_reviewer = MagicMock()

    def _reviewer_invoke(messages):
        nonlocal reviewer_calls
        reviewer_calls += 1
        if revise_once and reviewer_calls == 1:
            return SimpleNamespace(
                content=json.dumps(
                    {
                        "score": 5,
                        "factual_consistency": "Needs improvement.",
                        "citation_coverage": "Expand citations.",
                        "relevance": "Relevant.",
                        "completeness": "Needs detail.",
                        "clarity": "Clear.",
                        "unsupported_claims": "None.",
                        "has_significant_unsupported_claims": False,
                        "strengths": ["On topic."],
                        "weaknesses": ["Needs clearer analysis."],
                        "suggested_improvements": ["Refine analysis."],
                        "decision": "NEEDS_REVISION",
                        "revision_feedback": "Expand detailed analysis with source URL.",
                    }
                )
            )
        return SimpleNamespace(
            content=json.dumps(
                {
                    "score": 9,
                    "factual_consistency": "Consistent.",
                    "citation_coverage": "Complete.",
                    "relevance": "Relevant.",
                    "completeness": "Complete.",
                    "clarity": "Clear.",
                    "unsupported_claims": "None.",
                    "has_significant_unsupported_claims": False,
                    "strengths": ["Well grounded."],
                    "weaknesses": [],
                    "suggested_improvements": [],
                    "decision": "APPROVED",
                    "revision_feedback": "Approved.",
                }
            )
        )

    mock_reviewer.invoke.side_effect = _reviewer_invoke

    return build_workflow(
        settings,
        tavily_client=mock_tavily,
        writer_llm=mock_writer,
        reviewer_llm=mock_reviewer,
    )


def test_health_endpoint_and_missing_config() -> None:
    """Public health endpoint reports readiness without exposing API secrets."""
    app_ok = create_app(settings_loader=_test_settings)
    with TestClient(app_ok) as client:
        res = client.get("/api/health")
        assert res.status_code == 200
        assert res.json() == {
            "status": "ok",
            "service": "ResearchFlow AI",
            "model": "gemini-2.5-flash",
            "config_ready": True,
            "auth_configured": True,
            "supabase_configured": False,
            "active_jobs": 0,
        }
        assert "test-google-secret-xyz" not in res.text
        assert "test-tavily-secret-xyz" not in res.text
        assert TEST_JWT_SECRET not in res.text

    def _missing_loader():
        raise ConfigError("Missing required environment variable(s): GOOGLE_API_KEY")

    app_unconfigured = create_app(settings_loader=_missing_loader)
    with TestClient(app_unconfigured) as client:
        res = client.get("/api/health")
        assert res.status_code == 200
        assert res.json()["config_ready"] is False

        post_res = client.post(
            "/api/research",
            json={"topic": "Valid topic"},
            headers=_auth_headers(),
        )
        assert post_res.status_code == 503


def test_invalid_topic_validation_and_unknown_job_ids() -> None:
    """Invalid topics should return 422 and unknown research IDs should return 404."""
    headers = _auth_headers()
    app = create_app(
        settings_loader=_test_settings,
        workflow_factory=lambda s: _make_mock_workflow(s),
    )
    with TestClient(app) as client:
        assert client.post("/api/research", json={"topic": ""}, headers=headers).status_code == 422
        assert client.post("/api/research", json={"topic": "  ab  "}, headers=headers).status_code == 422
        assert client.post("/api/research", json={"topic": "x" * 301}, headers=headers).status_code == 422

        assert client.get("/api/research/does-not-exist", headers=headers).status_code == 404
        assert client.get("/api/research/does-not-exist/status", headers=headers).status_code == 404
        assert client.get("/api/research/does-not-exist/result", headers=headers).status_code == 404
        assert client.get("/api/research/does-not-exist/stream", headers=headers).status_code == 404
        assert client.delete("/api/research/does-not-exist", headers=headers).status_code == 404


def test_research_submission_status_result_and_sse_replay() -> None:
    """Authenticated job lifecycle with 1 revision emits SSE events and supports replay."""
    headers = _auth_headers()
    app = create_app(
        settings_loader=_test_settings,
        workflow_factory=lambda s: _make_mock_workflow(s, revise_once=True),
    )
    with TestClient(app) as client:
        create_res = client.post(
            "/api/research",
            json={"topic": "Grid-scale batteries"},
            headers=headers,
        )
        assert create_res.status_code == 202
        created = create_res.json()
        research_id = created["research_id"]
        assert created["topic"] == "Grid-scale batteries"
        assert created["max_revisions"] == 2

        status_payload = _wait_for_terminal_status(client, research_id, headers)
        assert status_payload["status"] == "completed"
        assert status_payload["revision_count"] == 1
        assert status_payload["final_status"] == "APPROVED"
        assert status_payload["latest_score"] == 9
        assert status_payload["agent_states"] == {
            "researcher": "completed",
            "writer": "completed",
            "reviewer": "completed",
        }

        result_res = client.get(f"/api/research/{research_id}/result", headers=headers)
        assert result_res.status_code == 200
        result = result_res.json()
        assert result["approved"] is True
        assert result["final_status"] == "APPROVED"
        assert result["revision_count"] == 1
        assert len(result["sources"]) == 1
        assert len(result["review_history"]) == 2
        assert result["source_validation"]["citation_coverage_percent"] == 100.0

        stream_res = client.get(f"/api/research/{research_id}/stream", headers=headers)
        assert stream_res.status_code == 200
        frames = _parse_sse_frames(stream_res.text)
        event_types = [f["event"] for f in frames]
        assert event_types[0] == "research_started"
        assert "researcher_started" in event_types
        assert "researcher_completed" in event_types
        assert "writer_started" in event_types
        assert "writer_completed" in event_types
        assert "reviewer_started" in event_types
        assert "reviewer_completed" in event_types
        assert "revision_started" in event_types
        assert event_types[-1] == "research_completed"
        assert frames[-1]["data"]["research_id"] == research_id

        midpoint = frames[3]["id"]
        replay_res = client.get(
            f"/api/research/{research_id}/stream",
            headers={**headers, "Last-Event-ID": str(midpoint)},
        )
        assert replay_res.status_code == 200
        replayed = _parse_sse_frames(replay_res.text)
        assert len(replayed) == len(frames) - 4
        assert all(f["id"] > midpoint for f in replayed)

        query_replay = client.get(
            f"/api/research/{research_id}/stream?last_event_id={frames[-1]['id']}",
            headers=headers,
        )
        assert query_replay.status_code == 200
        assert _parse_sse_frames(query_replay.text) == []
        assert (
            client.get(f"/api/research/{research_id}/status", headers=headers).json()["events_count"]
            == len(frames)
        )


def test_workflow_failure_is_isolated_and_sanitized() -> None:
    """Failed workflow emits research_failed, redacts keys, and returns 409 on /result."""
    settings = _test_settings()
    headers = _auth_headers()

    def _failing_workflow(s: Settings):
        mock_tavily = MagicMock()
        mock_tavily.search.side_effect = RuntimeError(
            f"Tavily 401 with {s.tavily_api_key}"
        )
        return build_workflow(s, tavily_client=mock_tavily)

    app = create_app(settings_loader=lambda: settings, workflow_factory=_failing_workflow)
    with TestClient(app) as client:
        res = client.post(
            "/api/research",
            json={"topic": "Failing search topic"},
            headers=headers,
        )
        assert res.status_code == 202
        research_id = res.json()["research_id"]

        final_status = _wait_for_terminal_status(client, research_id, headers)
        assert final_status["status"] == "failed"
        assert final_status["agent_states"]["researcher"] == "failed"
        assert settings.tavily_api_key not in (final_status["error"] or "")

        result_res = client.get(f"/api/research/{research_id}/result", headers=headers)
        assert result_res.status_code == 409
        assert settings.tavily_api_key not in result_res.text

        stream_res = client.get(f"/api/research/{research_id}/stream", headers=headers)
        frames = _parse_sse_frames(stream_res.text)
        assert frames[-1]["event"] == "research_failed"
        assert settings.tavily_api_key not in stream_res.text


def test_concurrent_research_isolation_and_concurrency_limit() -> None:
    """Concurrent jobs across users maintain separate states and enforce max_concurrent_jobs."""
    release_event = threading.Event()
    headers_a = _auth_headers(USER_A_ID, "alice@example.com")
    headers_b = _auth_headers(USER_B_ID, "bob@example.com")

    def _blocking_workflow(s: Settings):
        class _SlowWorkflow:
            def stream(self, initial_state, stream_mode="updates"):
                release_event.wait(timeout=3.0)
                topic = initial_state["topic"]
                yield {
                    "researcher": {
                        "sources": [
                            {
                                "title": f"Src {topic}",
                                "url": f"https://example.com/{topic.replace(' ', '-')}",
                                "content": f"Facts on {topic}.",
                                "score": 0.9,
                            }
                        ]
                    }
                }
                yield {"writer": {"report": f"## Executive Summary\n{topic}", "revision_count": 0}}
                yield {
                    "reviewer": {
                        "review": f"Review for {topic}",
                        "approved": True,
                        "revision_feedback": "",
                        "final_status": "APPROVED",
                        "review_history": [{"revision_number": 0, "score": 8, "decision": "APPROVED"}],
                        "source_validation": {
                            "source_validation": {
                                "total_sources": 1,
                                "valid_urls": [f"https://example.com/{topic.replace(' ', '-')}"],
                                "empty_url_indices": [],
                                "malformed_urls": [],
                                "duplicate_url_count": 0,
                                "all_urls_valid": True,
                            },
                            "cited_source_urls": [],
                            "uncited_source_urls": [],
                            "unmatched_report_urls": [],
                            "has_references_section": False,
                            "citation_coverage": 0.0,
                            "citation_coverage_percent": 0.0,
                            "disclaimer": "Syntactic check only.",
                        },
                    }
                }

        return _SlowWorkflow()

    app = create_app(
        settings_loader=_test_settings,
        workflow_factory=_blocking_workflow,
        max_concurrent_jobs=2,
    )
    with TestClient(app) as client:
        res1 = client.post("/api/research", json={"topic": "Topic Alpha"}, headers=headers_a)
        res2 = client.post("/api/research", json={"topic": "Topic Beta"}, headers=headers_b)
        assert res1.status_code == 202
        assert res2.status_code == 202
        id1 = res1.json()["research_id"]
        id2 = res2.json()["research_id"]
        assert id1 != id2

        res3 = client.post("/api/research", json={"topic": "Topic Gamma"}, headers=headers_a)
        assert res3.status_code == 429

        assert client.get(f"/api/research/{id1}/result", headers=headers_a).status_code == 409
        # Cross-user access while running must return 404
        assert client.get(f"/api/research/{id1}/status", headers=headers_b).status_code == 404

        release_event.set()
        _wait_for_terminal_status(client, id1, headers_a)
        _wait_for_terminal_status(client, id2, headers_b)

        r1 = client.get(f"/api/research/{id1}/result", headers=headers_a).json()
        r2 = client.get(f"/api/research/{id2}/result", headers=headers_b).json()
        assert r1["topic"] == "Topic Alpha"
        assert "Topic Alpha" in r1["report"]
        assert r2["topic"] == "Topic Beta"
        assert "Topic Beta" in r2["report"]


def test_cors_configuration_allows_frontend_origin() -> None:
    """CORS middleware should allow the configured Next.js origin and Authorization header."""
    app = create_app(settings_loader=_test_settings)
    with TestClient(app) as client:
        preflight = client.options(
            "/api/research",
            headers={
                "Origin": "http://localhost:3000",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Authorization, Content-Type",
            },
        )
        assert preflight.status_code == 200
        assert preflight.headers.get("access-control-allow-origin") == "http://localhost:3000"

        blocked = client.options(
            "/api/research",
            headers={
                "Origin": "https://evil.example.com",
                "Access-Control-Request-Method": "POST",
            },
        )
        assert "access-control-allow-origin" not in blocked.headers
