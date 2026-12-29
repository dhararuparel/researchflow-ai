"""Phase 5 tests for generation recovery, SSE replay across retries, and interrupted-job safety."""

from __future__ import annotations

import json
import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

from fastapi.testclient import TestClient
import jwt

from app.agents import AgentExecutionError
from app.api.auth import AuthenticatedUser
from app.api.main import create_app
from app.api.repository import InMemoryResearchRepository
from app.config import Settings
from app.graph.workflow import build_resume_workflow, build_workflow


TEST_SECRET = "phase5-recovery-jwt-secret-32-bytes!"
USER_A = "11111111-1111-4111-8111-111111111111"
USER_B = "22222222-2222-4222-8222-222222222222"


class _FakeAPIError(Exception):
    def __init__(self, message: str, code: int) -> None:
        super().__init__(message)
        self.code = code


def _settings() -> Settings:
    return Settings(
        google_api_key="test-google-key-phase5",
        tavily_api_key="test-tavily-key-phase5",
        llm_model="gemini-2.5-flash",
        supabase_url="https://proj.supabase.co",
        supabase_jwt_secret=TEST_SECRET,
        supabase_jwt_audience="authenticated",
    )


def _token(user_id: str, email: str) -> str:
    return jwt.encode(
        {
            "sub": user_id,
            "email": email,
            "aud": "authenticated",
            "iss": "https://proj.supabase.co/auth/v1",
            "exp": int(time.time()) + 3600,
        },
        TEST_SECRET,
        algorithm="HS256",
    )


def _headers(user_id: str = USER_A, email: str = "a@example.com") -> dict[str, str]:
    return {"Authorization": f"Bearer {_token(user_id, email)}"}


def _wait_terminal(client: TestClient, research_id: str, headers: dict[str, str]) -> dict:
    for _ in range(200):
        resp = client.get(f"/api/research/{research_id}/status", headers=headers)
        assert resp.status_code == 200
        body = resp.json()
        if body["status"] in {"completed", "failed", "cancelled", "interrupted"}:
            return body
        time.sleep(0.05)
    raise AssertionError("Timed out waiting for terminal job state.")


def _parse_sse(raw_text: str) -> list[dict]:
    events: list[dict] = []
    for block in raw_text.strip().split("\n\n"):
        if not block.strip() or block.strip().startswith(":"):
            continue
        for line in block.splitlines():
            if line.startswith("data:"):
                events.append(json.loads(line[5:].strip()))
    return events


def _sample_sources() -> list[dict]:
    return [
        {
            "title": "Solid-State Electrolyte Benchmark",
            "url": "https://example.com/solid-state",
            "content": "Sulfide electrolytes achieve 12 mS/cm ionic conductivity at 25C.",
            "score": 0.94,
        }
    ]


def _approved_review_json(score: int = 9) -> str:
    return json.dumps(
        {
            "score": score,
            "factual_consistency": "Grounded in retrieved evidence.",
            "citation_coverage": "URLs cited accurately.",
            "relevance": "Directly addresses topic.",
            "completeness": "Covers all seven sections.",
            "clarity": "Clear and structured.",
            "unsupported_claims": "None identified.",
            "has_significant_unsupported_claims": False,
            "strengths": ["Strong source grounding."],
            "weaknesses": [],
            "suggested_improvements": [],
            "decision": "APPROVED",
            "revision_feedback": "Approved.",
        }
    )


def test_writer_failure_preserves_evidence_and_retry_completes_without_tavily() -> None:
    """Writer 503 failure saves Tavily sources; POST /retry completes without calling Tavily."""
    repo = InMemoryResearchRepository()
    mock_tavily = MagicMock()
    mock_tavily.search.return_value = {"results": _sample_sources()}

    failing_writer = MagicMock()
    failing_writer.invoke.side_effect = _FakeAPIError("503 UNAVAILABLE", 503)

    recovering_writer = MagicMock()
    recovering_writer.invoke.return_value = SimpleNamespace(
        content=(
            "## Executive Summary\nSulfide electrolytes reach 12 mS/cm (https://example.com/solid-state).\n\n"
            "## References\n- https://example.com/solid-state"
        )
    )
    recovering_reviewer = MagicMock()
    recovering_reviewer.invoke.return_value = SimpleNamespace(content=_approved_review_json())

    app = create_app(
        settings_loader=_settings,
        repository=repo,
        workflow_factory=lambda s: build_workflow(
            s,
            tavily_client=mock_tavily,
            writer_llm=failing_writer,
            reviewer_llm=recovering_reviewer,
        ),
        resume_workflow_factory=lambda s: build_resume_workflow(
            s,
            writer_llm=recovering_writer,
            reviewer_llm=recovering_reviewer,
        ),
    )

    headers_a = _headers(USER_A, "a@example.com")
    headers_b = _headers(USER_B, "b@example.com")

    with TestClient(app) as client:
        submit = client.post(
            "/api/research",
            json={"topic": "Solid-state battery electrolytes"},
            headers=headers_a,
        )
        assert submit.status_code == 202
        research_id = submit.json()["research_id"]

        failed_status = _wait_terminal(client, research_id, headers_a)
        assert failed_status["status"] == "failed"
        assert failed_status["stage"] == "FAILED"
        assert failed_status["evidence_saved"] is True
        assert failed_status["recoverable"] is True
        assert failed_status["retry_count"] == 0
        assert failed_status["source_count"] == 1
        assert failed_status["agent_states"]["researcher"] == "completed"
        assert failed_status["agent_states"]["writer"] == "failed"
        assert mock_tavily.search.call_count == 1

        # Cross-user retry must be rejected with 404 (avoid leaking session existence)
        cross_retry = client.post(f"/api/research/{research_id}/retry", headers=headers_b)
        assert cross_retry.status_code == 404

        # Owner triggers generation retry
        retry_res = client.post(f"/api/research/{research_id}/retry", headers=headers_a)
        assert retry_res.status_code == 202
        retry_body = retry_res.json()
        assert retry_body["research_id"] == research_id
        assert retry_body["retry_count"] == 1
        assert retry_body["stage"] == "GENERATING"

        completed_status = _wait_terminal(client, research_id, headers_a)
        assert completed_status["status"] == "completed"
        assert completed_status["stage"] == "COMPLETED"
        assert completed_status["final_status"] == "APPROVED"
        assert completed_status["retry_count"] == 1
        assert completed_status["recoverable"] is False

        # Critical invariant: Tavily was NEVER called again during retry
        assert mock_tavily.search.call_count == 1
        assert recovering_writer.invoke.call_count == 1

        result = client.get(f"/api/research/{research_id}/result", headers=headers_a)
        assert result.status_code == 200
        res_json = result.json()
        assert res_json["research_id"] == research_id
        assert res_json["retry_count"] == 1
        assert res_json["stage"] == "COMPLETED"
        assert len(res_json["sources"]) == 1
        assert res_json["final_status"] == "APPROVED"
        assert "12 mS/cm" in res_json["report"]

        # SSE events have strictly increasing sequential IDs across initial + retry and support replay
        stream_all = client.get(f"/api/research/{research_id}/stream", headers=headers_a)
        assert stream_all.status_code == 200
        all_events = _parse_sse(stream_all.text)
        ids = [ev["id"] for ev in all_events]
        assert ids == list(range(1, len(all_events) + 1))
        assert any(ev["event_type"] == "retry_started" for ev in all_events)

        mid_id = all_events[2]["id"]
        replay = client.get(
            f"/api/research/{research_id}/stream",
            headers={**headers_a, "Last-Event-ID": str(mid_id)},
        )
        assert replay.status_code == 200
        replayed = _parse_sse(replay.text)
        assert [ev["id"] for ev in replayed] == list(range(mid_id + 1, len(all_events) + 1))

        # Approved completed session cannot be retried again
        non_recoverable = client.post(f"/api/research/{research_id}/retry", headers=headers_a)
        assert non_recoverable.status_code == 409


def test_second_retry_failure_keeps_evidence_and_review_failed_is_recoverable(
    monkeypatch,
) -> None:
    """Repeated Writer failure preserves saved_sources; REVIEW_FAILED is also recoverable."""
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    repo = InMemoryResearchRepository()
    mock_tavily = MagicMock()
    mock_tavily.search.return_value = {"results": _sample_sources()}

    failing_writer = MagicMock()
    failing_writer.invoke.side_effect = AgentExecutionError("400 Bad Request during test")

    app = create_app(
        settings_loader=_settings,
        repository=repo,
        workflow_factory=lambda s: build_workflow(
            s,
            tavily_client=mock_tavily,
            writer_llm=failing_writer,
            reviewer_llm=MagicMock(),
        ),
        resume_workflow_factory=lambda s: build_resume_workflow(
            s,
            writer_llm=failing_writer,
            reviewer_llm=MagicMock(),
        ),
    )

    headers = _headers(USER_A, "a@example.com")
    with TestClient(app) as client:
        submit = client.post("/api/research", json={"topic": "Retry second failure"}, headers=headers)
        rid = submit.json()["research_id"]
        _wait_terminal(client, rid, headers)

        # Retry #1 fails again -> evidence must remain intact!
        r1 = client.post(f"/api/research/{rid}/retry", headers=headers)
        assert r1.status_code == 202
        st1 = _wait_terminal(client, rid, headers)
        assert st1["status"] == "failed"
        assert st1["retry_count"] == 1
        assert st1["evidence_saved"] is True
        assert st1["recoverable"] is True
        assert st1["source_count"] == 1
        assert mock_tavily.search.call_count == 1

    # Also verify REVIEW_FAILED session is recoverable without calling Tavily again
    repo2 = InMemoryResearchRepository()
    user = AuthenticatedUser(user_id=USER_A, email="a@example.com", access_token="tok")
    repo2.create_session(user, "rev-fail-1", "Grid storage", "completed", "2026-01-01T00:00:00Z", stage="REVIEW_FAILED")
    repo2.update_session(
        user,
        "rev-fail-1",
        {
            "final_status": "REVIEW_FAILED",
            "saved_sources": _sample_sources(),
            "evidence_saved": True,
        },
    )
    ok_writer = MagicMock()
    ok_writer.invoke.return_value = SimpleNamespace(
        content="## Executive Summary\nRecovered (https://example.com/solid-state).\n\n## References\n- https://example.com/solid-state"
    )
    ok_reviewer = MagicMock()
    ok_reviewer.invoke.return_value = SimpleNamespace(content=_approved_review_json(8))
    mock_tavily2 = MagicMock()

    app2 = create_app(
        settings_loader=_settings,
        repository=repo2,
        workflow_factory=lambda s: build_workflow(s, tavily_client=mock_tavily2, writer_llm=ok_writer, reviewer_llm=ok_reviewer),
        resume_workflow_factory=lambda s: build_resume_workflow(s, writer_llm=ok_writer, reviewer_llm=ok_reviewer),
    )
    with TestClient(app2) as client2:
        retry_rf = client2.post("/api/research/rev-fail-1/retry", headers=headers)
        assert retry_rf.status_code == 202
        done = _wait_terminal(client2, "rev-fail-1", headers)
        assert done["final_status"] == "APPROVED"
        mock_tavily2.search.assert_not_called()


def test_concurrent_retry_rejected_and_interrupted_recovery_preserves_evidence(
    monkeypatch,
) -> None:
    """Concurrent retry returns 409 Conflict; interrupted startup recovery preserves saved_sources."""
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    repo = InMemoryResearchRepository()
    user = AuthenticatedUser(user_id=USER_A, email="a@example.com", access_token="tok")

    # Seed a stale running session that crashed AFTER saving Tavily evidence
    repo.create_session(user, "stale-job-1", "Stale recovery topic", "running", "2026-01-01T00:00:00Z", stage="GENERATING")
    repo.update_session(
        user,
        "stale-job-1",
        {"saved_sources": _sample_sources(), "evidence_saved": True},
    )

    # Also test a Researcher failure with NO saved evidence -> not recoverable (409)
    repo.create_session(user, "no-ev-1", "No evidence topic", "failed", "2026-01-01T00:00:00Z", stage="FAILED")

    entered = threading.Event()
    release = threading.Event()

    class _BlockingWriter:
        def invoke(self, _messages):
            entered.set()
            release.wait(timeout=5.0)
            return SimpleNamespace(
                content="## Executive Summary\nDone (https://example.com/solid-state).\n\n## References\n- https://example.com/solid-state"
            )

    ok_reviewer = MagicMock()
    ok_reviewer.invoke.return_value = SimpleNamespace(content=_approved_review_json())

    app = create_app(
        settings_loader=_settings,
        repository=repo,
        resume_workflow_factory=lambda s: build_resume_workflow(
            s,
            writer_llm=_BlockingWriter(),
            reviewer_llm=ok_reviewer,
        ),
    )

    headers = _headers(USER_A, "a@example.com")
    with TestClient(app) as client:
        # Startup lifespan recovered stale-job-1 -> interrupted + stage INTERRUPTED + still recoverable!
        stale_st = client.get("/api/research/stale-job-1/status", headers=headers).json()
        assert stale_st["status"] == "interrupted"
        assert stale_st["stage"] == "INTERRUPTED"
        assert stale_st["evidence_saved"] is True
        assert stale_st["recoverable"] is True

        # Session without evidence returns 409 on retry
        no_ev_res = client.post("/api/research/no-ev-1/retry", headers=headers)
        assert no_ev_res.status_code == 409

        # First retry starts and blocks inside Writer
        first = client.post("/api/research/stale-job-1/retry", headers=headers)
        assert first.status_code == 202
        assert entered.wait(timeout=3.0)

        # Second concurrent retry for same session must be rejected with 409
        second = client.post("/api/research/stale-job-1/retry", headers=headers)
        assert second.status_code == 409

        release.set()
        final_st = _wait_terminal(client, "stale-job-1", headers)
        assert final_st["status"] == "completed"
        assert final_st["final_status"] == "APPROVED"


def test_retry_auth_ineligible_states_and_exact_saved_evidence_passed_to_writer(
    monkeypatch,
) -> None:
    """Verify 401 unauth, 409 ineligible states, Writer receives saved_sources, and saved_sources stay unchanged."""
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    repo = InMemoryResearchRepository()
    user = AuthenticatedUser(user_id=USER_A, email="a@example.com", access_token="tok")
    sources = _sample_sources()

    # Ineligible states: cancelled, completed+APPROVED, completed+NEEDS_REVISION
    repo.create_session(user, "cancelled-1", "Cancelled topic", "cancelled", "2026-01-01T00:00:00Z", stage="CANCELLED")
    repo.update_session(user, "cancelled-1", {"saved_sources": sources, "evidence_saved": True})

    repo.create_session(user, "approved-1", "Approved topic", "completed", "2026-01-01T00:00:00Z", stage="COMPLETED")
    repo.update_session(user, "approved-1", {"final_status": "APPROVED", "saved_sources": sources, "evidence_saved": True})

    repo.create_session(user, "needs-rev-1", "Needs rev topic", "completed", "2026-01-01T00:00:00Z", stage="COMPLETED")
    repo.update_session(user, "needs-rev-1", {"final_status": "NEEDS_REVISION", "saved_sources": sources, "evidence_saved": True})

    # Eligible failed session with saved evidence
    repo.create_session(user, "elig-1", "Solid-state check", "failed", "2026-01-01T00:00:00Z", stage="FAILED")
    repo.update_session(user, "elig-1", {"saved_sources": sources, "evidence_saved": True})

    captured_prompts: list[str] = []

    class _CapturingWriter:
        def invoke(self, messages):
            captured_prompts.append(" ".join(str(getattr(m, "content", "")) for m in messages))
            return SimpleNamespace(
                content=(
                    "## Executive Summary\nSulfide electrolytes achieve 12 mS/cm (https://example.com/solid-state).\n\n"
                    "## References\n- https://example.com/solid-state"
                )
            )

    reviewer_calls = 0

    def _review_side_effect(_messages):
        nonlocal reviewer_calls
        reviewer_calls += 1
        return SimpleNamespace(content=_approved_review_json(9))

    mock_reviewer = MagicMock()
    mock_reviewer.invoke.side_effect = _review_side_effect
    mock_tavily = MagicMock()

    app = create_app(
        settings_loader=_settings,
        repository=repo,
        workflow_factory=lambda s: build_workflow(
            s, tavily_client=mock_tavily, writer_llm=_CapturingWriter(), reviewer_llm=mock_reviewer
        ),
        resume_workflow_factory=lambda s: build_resume_workflow(
            s, writer_llm=_CapturingWriter(), reviewer_llm=mock_reviewer
        ),
    )

    headers = _headers(USER_A, "a@example.com")
    with TestClient(app) as client:
        # Unauthenticated retry rejected
        assert client.post("/api/research/elig-1/retry").status_code == 401

        # Ineligible states rejected with 409
        for sid in ("cancelled-1", "approved-1", "needs-rev-1"):
            assert client.post(f"/api/research/{sid}/retry", headers=headers).status_code == 409

        # Eligible retry passes exact saved evidence to Writer & invokes Reviewer without Tavily
        res = client.post("/api/research/elig-1/retry", headers=headers)
        assert res.status_code == 202
        done = _wait_terminal(client, "elig-1", headers)
        assert done["status"] == "completed"
        assert done["final_status"] == "APPROVED"
        assert done["retry_count"] == 1
        assert done["revision_count"] == 0  # Retry count != revision count
        assert mock_tavily.search.call_count == 0
        assert reviewer_calls == 1
        assert len(captured_prompts) == 1
        assert "https://example.com/solid-state" in captured_prompts[0]
        assert "12 mS/cm ionic conductivity" in captured_prompts[0]
        # Original saved_sources remain intact and unchanged
        persisted_session = repo.get_session(user, "elig-1")
        assert persisted_session is not None
        assert persisted_session.saved_sources == sources


def test_retry_limit_enforced_separately_from_revision_limit(monkeypatch) -> None:
    """User-triggered retries stop at DEFAULT_MAX_GENERATION_RETRIES (3) and keep saved evidence."""
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    from app.api.repository import DEFAULT_MAX_GENERATION_RETRIES

    repo = InMemoryResearchRepository()
    user = AuthenticatedUser(user_id=USER_A, email="a@example.com", access_token="tok")
    sources = _sample_sources()
    repo.create_session(user, "limit-1", "Retry cap topic", "failed", "2026-01-01T00:00:00Z", stage="FAILED")
    repo.update_session(
        user,
        "limit-1",
        {"saved_sources": sources, "evidence_saved": True, "retry_count": 0},
    )

    failing_writer = MagicMock()
    failing_writer.invoke.side_effect = AgentExecutionError("400 Bad Request")
    mock_tavily = MagicMock()

    app = create_app(
        settings_loader=_settings,
        repository=repo,
        workflow_factory=lambda s: build_workflow(
            s, tavily_client=mock_tavily, writer_llm=failing_writer, reviewer_llm=MagicMock()
        ),
        resume_workflow_factory=lambda s: build_resume_workflow(
            s, writer_llm=failing_writer, reviewer_llm=MagicMock()
        ),
    )

    headers = _headers(USER_A, "a@example.com")
    with TestClient(app) as client:
        for expected_retry in range(1, DEFAULT_MAX_GENERATION_RETRIES + 1):
            r = client.post("/api/research/limit-1/retry", headers=headers)
            assert r.status_code == 202
            st = _wait_terminal(client, "limit-1", headers)
            assert st["status"] == "failed"
            assert st["retry_count"] == expected_retry
            assert st["revision_count"] == 0
            assert st["evidence_saved"] is True
            assert st["recoverable"] is (expected_retry < DEFAULT_MAX_GENERATION_RETRIES)

        # Retry #4 must be rejected with 409 Conflict
        blocked = client.post("/api/research/limit-1/retry", headers=headers)
        assert blocked.status_code == 409
        assert "limit" in blocked.json()["detail"].lower()

        # History endpoint also reports recoverable=False
        history = client.get("/api/research", headers=headers).json()
        item = next(x for x in history["items"] if x["research_id"] == "limit-1")
        assert item["retry_count"] == DEFAULT_MAX_GENERATION_RETRIES
        assert item["recoverable"] is False
        assert item["evidence_saved"] is True

        # Tavily never called and saved_sources preserved
        mock_tavily.search.assert_not_called()
        session = repo.get_session(user, "limit-1")
        assert session is not None and session.saved_sources == sources


def test_orphaned_queued_session_reconciles_to_interrupted_without_service_role(
    monkeypatch,
) -> None:
    """An orphaned prior-process queued session reconciles safely on owner read, preserving evidence."""
    repo = InMemoryResearchRepository()
    # Simulate startup sweep skipped (e.g., local dev without SUPABASE_SERVICE_ROLE_KEY).
    monkeypatch.setattr(repo, "recover_interrupted_jobs", lambda: 0)
    user_a = AuthenticatedUser(user_id=USER_A, email="a@example.com", access_token="tok-a")
    sources = _sample_sources()
    repo.create_session(
        user_a,
        "orphan-q-1",
        "Stuck queued topic",
        "queued",
        "2020-01-01T00:00:00+00:00",
        stage="QUEUED",
    )
    session = repo._sessions["orphan-q-1"]
    session.updated_at = "2020-01-01T00:00:00+00:00"
    session.saved_sources = list(sources)
    session.evidence_saved = True

    app = create_app(settings_loader=_settings, repository=repo)
    headers_a = _headers(USER_A, "a@example.com")
    headers_b = _headers(USER_B, "b@example.com")

    with TestClient(app) as client:
        # Cross-user access must still 404 without mutating state
        assert client.get("/api/research/orphan-q-1/status", headers=headers_b).status_code == 404

        # Owner status fetch reconciles stale queued -> interrupted & marks recoverable
        status_res = client.get("/api/research/orphan-q-1/status", headers=headers_a)
        assert status_res.status_code == 200
        body = status_res.json()
        assert body["status"] == "interrupted"
        assert body["stage"] == "INTERRUPTED"
        assert body["evidence_saved"] is True
        assert body["recoverable"] is True
        assert repo.get_session(user_a, "orphan-q-1").saved_sources == sources


def test_start_job_executor_failure_marks_job_failed_instead_of_queued() -> None:
    """If worker scheduling raises, the job transitions cleanly to failed instead of hanging in queued."""
    from app.api.manager import ResearchJobManager

    repo = InMemoryResearchRepository()
    mgr = ResearchJobManager(settings_loader=_settings, repository=repo)
    user = AuthenticatedUser(user_id=USER_A, email="a@example.com", access_token="tok-a")
    mgr._executor.submit = MagicMock(side_effect=RuntimeError("executor shutdown"))  # type: ignore[method-assign]

    try:
        mgr.start_job("Queue failure test", user)
        raise AssertionError("Expected RuntimeError")
    except RuntimeError:
        pass

    rows, total = repo.list_sessions(user)
    assert total == 1
    assert rows[0]["status"] == "failed"
    assert rows[0]["stage"] == "FAILED"
    assert "executor shutdown" in (rows[0]["error_message"] or "")


def test_history_list_reconciles_orphaned_queued_so_it_can_be_deleted(monkeypatch) -> None:
    """Stale queued sessions absent from memory reconcile to interrupted on list and can be deleted."""
    repo = InMemoryResearchRepository()
    monkeypatch.setattr(repo, "recover_interrupted_jobs", lambda: 0)
    user_a = AuthenticatedUser(user_id=USER_A, email="a@example.com", access_token="tok-a")
    sources = _sample_sources()
    repo.create_session(
        user_a,
        "orphan-list-1",
        "Old queued topic",
        "queued",
        "2020-01-01T00:00:00+00:00",
        stage="QUEUED",
    )
    session = repo._sessions["orphan-list-1"]
    session.updated_at = "2020-01-01T00:00:00+00:00"
    session.saved_sources = list(sources)
    session.evidence_saved = True

    app = create_app(settings_loader=_settings, repository=repo)
    headers_a = _headers(USER_A, "a@example.com")

    with TestClient(app) as client:
        listed = client.get("/api/research", headers=headers_a)
        assert listed.status_code == 200
        items = listed.json()["items"]
        assert len(items) == 1
        assert items[0]["status"] == "interrupted"
        assert items[0]["stage"] == "INTERRUPTED"
        assert items[0]["recoverable"] is True

        deleted = client.delete("/api/research/orphan-list-1", headers=headers_a)
        assert deleted.status_code == 200
        assert deleted.json() == {"deleted": True, "research_id": "orphan-list-1"}



