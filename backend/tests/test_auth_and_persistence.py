"""Tests for Phase 4 JWT auth, cross-user authorization, persistence, and recovery."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

from fastapi.testclient import TestClient
import jwt

from app.api.auth import AuthenticatedUser
from app.api.main import create_app
from app.api.repository import (
    INTERRUPTED_ERROR_MESSAGE,
    InMemoryResearchRepository,
    PersistenceError,
    SupabaseResearchRepository,
)
from app.config import Settings
from app.graph.workflow import build_workflow

TEST_SECRET = "phase4-unit-test-hmac-secret-key-32bytes"
USER_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
USER_B = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"


def _settings() -> Settings:
    return Settings(
        google_api_key="fake-google",
        tavily_api_key="fake-tavily",
        llm_model="gemini-2.5-flash",
        supabase_url="https://proj.supabase.co",
        supabase_anon_key="fake-anon-key",
        supabase_service_role_key="fake-service-role-secret",
        supabase_jwt_secret=TEST_SECRET,
        supabase_jwt_audience="authenticated",
    )


def _jwt_for(
    sub: str = USER_A,
    *,
    email: str = "user@example.com",
    secret: str = TEST_SECRET,
    aud: str = "authenticated",
    iss: str = "https://proj.supabase.co/auth/v1",
    exp_delta: timedelta = timedelta(minutes=30),
    alg: str = "HS256",
) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": sub,
        "email": email,
        "aud": aud,
        "iss": iss,
        "iat": int(now.timestamp()),
        "exp": int((now + exp_delta).timestamp()),
    }
    return jwt.encode(payload, secret, algorithm=alg)


def _mock_workflow(settings: Settings):
    mock_tavily = MagicMock()
    mock_tavily.search.return_value = {
        "results": [
            {
                "title": "Persistent Source",
                "url": "https://example.com/persist",
                "content": "Evidence snippet for persistence test.",
                "score": 0.94,
            }
        ]
    }
    mock_writer = MagicMock()
    mock_writer.invoke.return_value = SimpleNamespace(
        content=(
            "## Executive Summary\nGrounded summary (https://example.com/persist).\n\n"
            "## References\n- https://example.com/persist"
        )
    )
    mock_reviewer = MagicMock()
    mock_reviewer.invoke.return_value = SimpleNamespace(
        content=json.dumps(
            {
                "score": 9,
                "factual_consistency": "Matches snippet.",
                "citation_coverage": "Complete.",
                "relevance": "Relevant.",
                "completeness": "Complete.",
                "clarity": "Clear.",
                "unsupported_claims": "None.",
                "has_significant_unsupported_claims": False,
                "strengths": ["Strong grounding."],
                "weaknesses": [],
                "suggested_improvements": [],
                "decision": "APPROVED",
                "revision_feedback": "Approved.",
            }
        )
    )
    return build_workflow(
        settings,
        tavily_client=mock_tavily,
        writer_llm=mock_writer,
        reviewer_llm=mock_reviewer,
    )


def _wait_done(client: TestClient, research_id: str, headers: dict[str, str]) -> dict:
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        res = client.get(f"/api/research/{research_id}/status", headers=headers)
        data = res.json()
        if data["status"] in {"completed", "failed", "cancelled", "interrupted"}:
            return data
        time.sleep(0.02)
    raise AssertionError("Timed out waiting for job completion")


def test_authentication_rejects_missing_invalid_expired_and_unsigned_tokens() -> None:
    """Protected routes must enforce verified Supabase JWTs."""
    app = create_app(
        settings_loader=_settings,
        workflow_factory=_mock_workflow,
        repository=InMemoryResearchRepository(),
    )
    with TestClient(app) as client:
        # Missing token
        assert client.get("/api/research").status_code == 401
        assert client.post("/api/research", json={"topic": "AI safety"}).status_code == 401
        assert client.get("/api/profile").status_code == 401

        # Invalid signature
        bad_sig = _jwt_for(secret="wrong-secret-key-not-matching-server!")
        assert client.get("/api/research", headers={"Authorization": f"Bearer {bad_sig}"}).status_code == 401

        # Expired token
        expired = _jwt_for(exp_delta=timedelta(minutes=-5))
        assert client.get("/api/research", headers={"Authorization": f"Bearer {expired}"}).status_code == 401

        # Wrong audience / issuer
        wrong_aud = _jwt_for(aud="anon")
        assert client.get("/api/research", headers={"Authorization": f"Bearer {wrong_aud}"}).status_code == 401
        wrong_iss = _jwt_for(iss="https://evil.example.com/auth/v1")
        assert client.get("/api/research", headers={"Authorization": f"Bearer {wrong_iss}"}).status_code == 401

        # Unsigned alg=none token
        unsigned = jwt.encode(
            {"sub": USER_A, "exp": int((datetime.now(timezone.utc) + timedelta(minutes=10)).timestamp())},
            key="",
            algorithm="none",
        )
        assert client.get("/api/research", headers={"Authorization": f"Bearer {unsigned}"}).status_code == 401

        # Non-UUID subject
        bad_sub = _jwt_for(sub="not-a-uuid")
        assert client.get("/api/research", headers={"Authorization": f"Bearer {bad_sub}"}).status_code == 401

        # Valid token succeeds
        valid = _jwt_for(USER_A, email="alice@example.com")
        profile_res = client.get("/api/profile", headers={"Authorization": f"Bearer {valid}"})
        assert profile_res.status_code == 200
        assert profile_res.json()["id"] == USER_A
        assert profile_res.json()["email"] == "alice@example.com"


def test_cross_user_isolation_and_cascading_delete() -> None:
    """User B must not read, stream, cancel, or delete User A's research sessions."""
    repo = InMemoryResearchRepository()
    app = create_app(
        settings_loader=_settings,
        workflow_factory=_mock_workflow,
        repository=repo,
    )
    headers_a = {"Authorization": f"Bearer {_jwt_for(USER_A, email='a@example.com')}"}
    headers_b = {"Authorization": f"Bearer {_jwt_for(USER_B, email='b@example.com')}"}

    with TestClient(app) as client:
        # Even if client injects a bogus user_id field, server derives user_id from JWT.
        create_res = client.post(
            "/api/research",
            json={"topic": "Quantum error correction", "user_id": USER_B},
            headers=headers_a,
        )
        assert create_res.status_code == 202
        research_id = create_res.json()["research_id"]

        _wait_done(client, research_id, headers_a)

        # User A has full access
        assert client.get(f"/api/research/{research_id}", headers=headers_a).status_code == 200
        assert client.get(f"/api/research/{research_id}/status", headers=headers_a).status_code == 200
        assert client.get(f"/api/research/{research_id}/result", headers=headers_a).status_code == 200
        assert client.get(f"/api/research/{research_id}/stream", headers=headers_a).status_code == 200
        list_a = client.get("/api/research", headers=headers_a).json()
        assert list_a["total"] == 1

        # User B receives 404 everywhere (never leaks existence) and sees empty history
        assert client.get(f"/api/research/{research_id}", headers=headers_b).status_code == 404
        assert client.get(f"/api/research/{research_id}/status", headers=headers_b).status_code == 404
        assert client.get(f"/api/research/{research_id}/result", headers=headers_b).status_code == 404
        assert client.get(f"/api/research/{research_id}/stream", headers=headers_b).status_code == 404
        assert client.post(f"/api/research/{research_id}/cancel", headers=headers_b).status_code == 404
        assert client.delete(f"/api/research/{research_id}", headers=headers_b).status_code == 404
        list_b = client.get("/api/research", headers=headers_b).json()
        assert list_b["total"] == 0
        assert list_b["items"] == []

        # User A deletes session -> cascades result & events
        del_res = client.delete(f"/api/research/{research_id}", headers=headers_a)
        assert del_res.status_code == 200
        assert del_res.json()["deleted"] is True
        assert client.get(f"/api/research/{research_id}", headers=headers_a).status_code == 404
        assert client.get(f"/api/research/{research_id}/result", headers=headers_a).status_code == 404


def test_persistence_across_restart_and_interrupted_job_recovery() -> None:
    """Completed jobs remain readable after restart; stale running jobs become interrupted."""
    shared_repo = InMemoryResearchRepository()
    headers_a = {"Authorization": f"Bearer {_jwt_for(USER_A)}"}

    # Instance 1 runs a job to completion
    app1 = create_app(
        settings_loader=_settings,
        workflow_factory=_mock_workflow,
        repository=shared_repo,
    )
    with TestClient(app1) as client1:
        res = client1.post(
            "/api/research",
            json={"topic": "Perovskite solar cells"},
            headers=headers_a,
        )
        completed_id = res.json()["research_id"]
        _wait_done(client1, completed_id, headers_a)

    # Simulate an uncompleted job left behind by a crashed process
    user_a = AuthenticatedUser(user_id=USER_A, email="a@example.com", access_token="tok")
    crashed_id = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"
    shared_repo.create_session(
        user_a,
        crashed_id,
        "Interrupted topic",
        "running",
        datetime.now(timezone.utc).isoformat(),
    )

    # Instance 2 starts up (new memory, same persistent repository)
    workflow_factory_called = False

    def _no_rerun_factory(s):
        nonlocal workflow_factory_called
        workflow_factory_called = True
        return _mock_workflow(s)

    app2 = create_app(
        settings_loader=_settings,
        workflow_factory=_no_rerun_factory,
        repository=shared_repo,
    )
    with TestClient(app2) as client2:
        # Crashed job must be marked interrupted, never completed or auto-rerun
        crashed_status = client2.get(f"/api/research/{crashed_id}/status", headers=headers_a)
        assert crashed_status.status_code == 200
        assert crashed_status.json()["status"] == "interrupted"
        assert INTERRUPTED_ERROR_MESSAGE in crashed_status.json()["error"]
        assert client2.get(f"/api/research/{crashed_id}/result", headers=headers_a).status_code == 409

        # Completed job from Instance 1 is readable and replays persisted events without rerun
        history = client2.get("/api/research?q=Perovskite&status=completed", headers=headers_a).json()
        assert history["total"] == 1
        assert history["items"][0]["research_id"] == completed_id
        assert history["items"][0]["review_score"] == 9

        result = client2.get(f"/api/research/{completed_id}/result", headers=headers_a)
        assert result.status_code == 200
        assert "https://example.com/persist" in result.json()["report"]

        replay = client2.get(
            f"/api/research/{completed_id}/stream",
            headers={**headers_a, "Last-Event-ID": "2"},
        )
        assert replay.status_code == 200
        assert "research_completed" in replay.text
        assert workflow_factory_called is False


def test_supabase_repository_sends_user_jwt_for_rls_and_redacts_errors() -> None:
    """SupabaseResearchRepository must authenticate PostgREST requests with the user's JWT."""
    mock_http = MagicMock()
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.headers = {"content-range": "0-0/1"}
    mock_resp.json.return_value = [
        {
            "id": "dddddddd-dddd-4ddd-8ddd-dddddddddddd",
            "user_id": USER_A,
            "topic": "RLS check",
            "status": "completed",
            "final_status": "APPROVED",
            "created_at": "2026-12-18T00:00:00Z",
            "started_at": "2026-12-18T00:00:01Z",
            "completed_at": "2026-12-18T00:00:10Z",
            "updated_at": "2026-12-18T00:00:10Z",
            "error_message": None,
            "research_results": [{"review_score": 9.0, "revision_count": 0}],
        }
    ]
    mock_http.request.return_value = mock_resp

    repo = SupabaseResearchRepository(_settings, http_client=mock_http)
    user = AuthenticatedUser(user_id=USER_A, email="a@example.com", access_token="user-jwt-secret")
    rows, total = repo.list_sessions(user, q="RLS")

    assert total == 1
    assert rows[0]["topic"] == "RLS check"
    call_kwargs = mock_http.request.call_args.kwargs
    assert call_kwargs["headers"]["Authorization"] == "Bearer user-jwt-secret"
    assert call_kwargs["headers"]["apikey"] == "fake-anon-key"

    # Error path must redact keys and user token
    err_resp = MagicMock()
    err_resp.status_code = 403
    err_resp.text = "Rejected token user-jwt-secret with key fake-anon-key"
    mock_http.request.return_value = err_resp

    try:
        repo.get_session(user, "dddddddd-dddd-4ddd-8ddd-dddddddddddd")
        raise AssertionError("Expected PersistenceError")
    except PersistenceError as exc:
        msg = str(exc)
        assert "user-jwt-secret" not in msg
        assert "fake-anon-key" not in msg
