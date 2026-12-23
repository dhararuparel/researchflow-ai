"""Security and remediation regression tests for Pre-Phase 6 findings."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from app.api.auth import AuthenticatedUser
from app.api.manager import _persisted_result_to_schema
from app.api.repository import (
    InMemoryResearchRepository,
    PersistenceError,
    SupabaseResearchRepository,
    _escape_postgrest_ilike,
)
from app.config import Settings

USER_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
USER_B = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
SESSION_A = "11111111-1111-4111-8111-111111111111"
SESSION_B = "22222222-2222-4222-8222-222222222222"
RESULT_ID = "33333333-3333-4333-8333-333333333333"
EVENT_ID = "44444444-4444-4444-8444-444444444444"
SERVICE_KEY = "super-secret-service-role-key-do-not-leak"


def _settings(*, with_service_role: bool = True, jwt_secret: str = "") -> Settings:
    return Settings(
        google_api_key="fake-google-key",
        tavily_api_key="fake-tavily-key",
        llm_model="gemini-2.5-flash",
        supabase_url="https://proj.supabase.co",
        supabase_anon_key="fake-anon-key",
        supabase_service_role_key=SERVICE_KEY if with_service_role else "",
        supabase_jwt_secret=jwt_secret,
        supabase_jwt_audience="authenticated",
    )


def _response(status_code: int, payload=None, *, text: str = "", headers=None) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.text = text
    resp.headers = headers or {}
    resp.json.return_value = payload if payload is not None else []
    return resp


def _session_row(
    *,
    session_id: str = SESSION_A,
    user_id: str = USER_A,
    status: str = "completed",
    stage: str = "REVIEW_FAILED",
    final_status: str | None = "REVIEW_FAILED",
    error_message: str | None = None,
) -> dict:
    return {
        "id": session_id,
        "user_id": user_id,
        "topic": "Grid-scale batteries",
        "status": status,
        "stage": stage,
        "final_status": final_status,
        "saved_sources": [],
        "evidence_saved": True,
        "retry_count": 0,
        "created_at": "2026-12-21T00:00:00Z",
        "started_at": "2026-12-21T00:00:01Z",
        "completed_at": "2026-12-21T00:00:10Z",
        "updated_at": "2026-12-21T00:00:10Z",
        "error_message": error_message,
    }


def _result_row(
    *,
    research_id: str = SESSION_A,
    final_status: str = "REVIEW_FAILED",
    report_markdown: str = "## Executive Summary\nPreserved writer draft.",
    review_history: list | None = None,
) -> dict:
    return {
        "id": RESULT_ID,
        "research_id": research_id,
        "sources": [{"title": "S1", "url": "https://example.com/s1", "content": "c", "score": 0.9}],
        "report_markdown": report_markdown,
        "review_score": 0,
        "review_feedback": "Review Status: REVIEW_FAILED",
        "source_validation": {},
        "final_status": final_status,
        "revision_count": 0,
        "review_history": review_history
        if review_history is not None
        else [{"revision_number": 0, "score": 0, "decision": "REVIEW_FAILED"}],
        "created_at": "2026-12-21T00:00:10Z",
        "updated_at": "2026-12-21T00:00:10Z",
    }


def test_httpx_is_explicitly_declared_in_requirements() -> None:
    req_path = Path(__file__).resolve().parents[1] / "requirements.txt"
    lines = [
        line.strip().lower()
        for line in req_path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    assert any(line.startswith("httpx") for line in lines)


def test_jwks_mode_does_not_require_jwt_secret() -> None:
    settings = _settings(with_service_role=False, jwt_secret="")
    assert settings.auth_configured is True
    assert settings.supabase_configured is True


def test_missing_or_malformed_auth_context_fails_closed() -> None:
    mock_http = MagicMock()
    repo = SupabaseResearchRepository(_settings, http_client=mock_http)

    bad_users = [
        None,
        AuthenticatedUser(user_id=USER_A, email="a@example.com", access_token=""),
        AuthenticatedUser(user_id=USER_A, email="a@example.com", access_token="   "),
        AuthenticatedUser(user_id=USER_A, email="a@example.com", access_token="tok\r\nX-Injected: 1"),
        AuthenticatedUser(user_id="not-a-uuid", email="a@example.com", access_token="tok"),
    ]
    for bad_user in bad_users:
        with pytest.raises(PersistenceError):
            repo.update_session(bad_user, SESSION_A, {"status": "failed"})  # type: ignore[arg-type]
        with pytest.raises(PersistenceError):
            repo.get_session(bad_user, SESSION_A)  # type: ignore[arg-type]

    valid_user = AuthenticatedUser(user_id=USER_A, email="a@example.com", access_token="tok")
    for bad_id in ("", "not-a-uuid", f"{SESSION_A},user_id.eq.{USER_B}"):
        with pytest.raises(PersistenceError):
            repo.update_session(valid_user, bad_id, {"status": "failed"})
        with pytest.raises(PersistenceError):
            repo.upsert_result(valid_user, bad_id, {"report_markdown": "x"})
        with pytest.raises(PersistenceError):
            repo.append_event(valid_user, bad_id, 1, "evt", {}, "2026-12-21T00:00:00Z")

    mock_http.request.assert_not_called()


def test_service_role_fallback_verifies_ownership_and_strips_immutable_fields() -> None:
    user_a = AuthenticatedUser(user_id=USER_A, email="a@example.com", access_token="expired-jwt")

    # 1. update_session: owner succeeds, immutable user_id/id stripped, ownership checked first
    mock_http = MagicMock()
    mock_http.request.side_effect = [
        _response(401, text="JWT expired"),
        _response(200, [{"id": SESSION_A, "user_id": USER_A}]),
        _response(200, [_session_row(status="failed", stage="FAILED", final_status=None)]),
    ]
    repo = SupabaseResearchRepository(_settings, http_client=mock_http)
    updated = repo.update_session(
        user_a,
        SESSION_A,
        {"status": "failed", "stage": "FAILED", "user_id": USER_B, "id": SESSION_B},
    )
    assert updated is not None
    assert mock_http.request.call_count == 3
    verify_call, svc_patch = mock_http.request.call_args_list[1], mock_http.request.call_args_list[2]
    assert verify_call.args[0] == "GET"
    assert verify_call.kwargs["params"]["id"] == f"eq.{SESSION_A}"
    assert verify_call.kwargs["params"]["user_id"] == f"eq.{USER_A}"
    assert svc_patch.args[0] == "PATCH"
    assert svc_patch.kwargs["params"]["user_id"] == f"eq.{USER_A}"
    assert "user_id" not in svc_patch.kwargs["json"]
    assert "id" not in svc_patch.kwargs["json"]

    # 2. update_session: cross-user ownership fails closed (NO privileged PATCH issued)
    mock_http_cross = MagicMock()
    mock_http_cross.request.side_effect = [
        _response(401, text="JWT expired"),
        _response(200, []),  # No row owned by USER_B for SESSION_A
    ]
    repo_cross = SupabaseResearchRepository(_settings, http_client=mock_http_cross)
    user_b = AuthenticatedUser(user_id=USER_B, email="b@example.com", access_token="expired-jwt-b")
    with pytest.raises(PersistenceError, match="ownership"):
        repo_cross.update_session(user_b, SESSION_A, {"status": "failed"})
    assert mock_http_cross.request.call_count == 2  # Never attempted PATCH with service role!

    # 3. upsert_result: cross-user blocked BEFORE privileged POST
    mock_http_res = MagicMock()
    mock_http_res.request.side_effect = [
        _response(401, text="JWT expired"),
        _response(200, [{"id": SESSION_A, "user_id": USER_A}]),  # Mismatched owner
    ]
    repo_res = SupabaseResearchRepository(_settings, http_client=mock_http_res)
    with pytest.raises(PersistenceError, match="ownership"):
        repo_res.upsert_result(
            user_b,
            SESSION_A,
            {"research_id": SESSION_B, "user_id": USER_B, "report_markdown": "hijack"},
        )
    assert mock_http_res.request.call_count == 2

    # 4. append_event: cross-user blocked BEFORE privileged POST
    mock_http_ev = MagicMock()
    mock_http_ev.request.side_effect = [
        _response(401, text="JWT expired"),
        _response(200, []),
    ]
    repo_ev = SupabaseResearchRepository(_settings, http_client=mock_http_ev)
    with pytest.raises(PersistenceError, match="ownership"):
        repo_ev.append_event(user_b, SESSION_A, 1, "spoof", {}, "2026-12-21T00:00:00Z")
    assert mock_http_ev.request.call_count == 2

    # 5. upsert_result: owner succeeds and pins research_id
    mock_http_ok = MagicMock()
    mock_http_ok.request.side_effect = [
        _response(401, text="JWT expired"),
        _response(200, [{"id": SESSION_A, "user_id": USER_A}]),
        _response(200, [_result_row()]),
    ]
    repo_ok = SupabaseResearchRepository(_settings, http_client=mock_http_ok)
    saved = repo_ok.upsert_result(
        user_a,
        SESSION_A,
        {"research_id": SESSION_B, "final_status": "REVIEW_FAILED", "report_markdown": "ok"},
    )
    assert saved.research_id == SESSION_A
    svc_post_body = mock_http_ok.request.call_args_list[2].kwargs["json"]
    assert svc_post_body["research_id"] == SESSION_A


def test_reads_create_delete_and_profile_never_use_service_role_fallback() -> None:
    mock_http = MagicMock()
    mock_http.request.return_value = _response(401, text=f"Invalid JWT {SERVICE_KEY}")
    repo = SupabaseResearchRepository(_settings, http_client=mock_http)
    user = AuthenticatedUser(user_id=USER_A, email="a@example.com", access_token="bad-jwt")

    ops = [
        lambda: repo.get_session(user, SESSION_A),
        lambda: repo.list_sessions(user),
        lambda: repo.get_result(user, SESSION_A),
        lambda: repo.list_events(user, SESSION_A),
        lambda: repo.get_profile(user),
        lambda: repo.update_profile(user, "New Name"),
        lambda: repo.create_session(user, SESSION_A, "Topic", "queued", "2026-12-21T00:00:00Z"),
        lambda: repo.delete_session(user, SESSION_A),
    ]
    for op in ops:
        mock_http.request.reset_mock()
        with pytest.raises(PersistenceError) as exc_info:
            op()
        assert SERVICE_KEY not in str(exc_info.value)
        assert mock_http.request.call_count == 1
        headers = mock_http.request.call_args.kwargs["headers"]
        assert headers["Authorization"] == "Bearer bad-jwt"


def test_in_memory_repository_prevents_ownership_mutation_and_overwrite() -> None:
    repo = InMemoryResearchRepository()
    user_a = AuthenticatedUser(user_id=USER_A, email="a@example.com", access_token="tok-a")
    user_b = AuthenticatedUser(user_id=USER_B, email="b@example.com", access_token="tok-b")

    repo.create_session(user_a, SESSION_A, "Original topic", "queued", "2026-12-21T00:00:00Z")
    updated = repo.update_session(
        user_a,
        SESSION_A,
        {"user_id": USER_B, "id": SESSION_B, "status": "running"},
    )
    assert updated is not None
    assert updated.user_id == USER_A
    assert updated.id == SESSION_A
    assert updated.status == "running"

    with pytest.raises(PersistenceError):
        repo.create_session(user_b, SESSION_A, "Hijack", "queued", "2026-12-21T00:00:00Z")


def test_review_failed_persisted_literally_and_legacy_records_stay_readable() -> None:
    # Supabase repository writes literal REVIEW_FAILED (no downgrade to NEEDS_REVISION)
    mock_http = MagicMock()
    mock_http.request.side_effect = [
        _response(200, [_session_row(final_status="REVIEW_FAILED", stage="REVIEW_FAILED")]),
        _response(200, [_result_row(final_status="REVIEW_FAILED")]),
    ]
    repo = SupabaseResearchRepository(_settings, http_client=mock_http)
    user = AuthenticatedUser(user_id=USER_A, email="a@example.com", access_token="tok")

    session = repo.update_session(
        user,
        SESSION_A,
        {
            "status": "completed",
            "stage": "REVIEW_FAILED",
            "final_status": "REVIEW_FAILED",
            "error_message": "REVIEW_FAILED: Gemini unavailable",
        },
    )
    result = repo.upsert_result(
        user,
        SESSION_A,
        {
            "sources": [],
            "report_markdown": "## Executive Summary\nPreserved draft.",
            "review_score": 0,
            "review_feedback": "Review Status: REVIEW_FAILED",
            "final_status": "REVIEW_FAILED",
            "revision_count": 0,
            "review_history": [{"revision_number": 0, "score": 0, "decision": "REVIEW_FAILED"}],
        },
    )
    assert mock_http.request.call_args_list[0].kwargs["json"]["final_status"] == "REVIEW_FAILED"
    assert mock_http.request.call_args_list[1].kwargs["json"]["final_status"] == "REVIEW_FAILED"
    assert session is not None and session.final_status == "REVIEW_FAILED"
    assert result.final_status == "REVIEW_FAILED"
    assert "Preserved writer draft." in result.report_markdown
    assert _persisted_result_to_schema(session, result).approved is False

    # Legacy historical records downgraded to NEEDS_REVISION remain readable as REVIEW_FAILED
    legacy_session = SupabaseResearchRepository._to_session(
        _session_row(
            final_status="NEEDS_REVISION",
            stage="REVIEW_FAILED",
            error_message="REVIEW_FAILED: historical failure",
        )
    )
    legacy_result = SupabaseResearchRepository._to_result(
        _result_row(
            final_status="NEEDS_REVISION",
            review_history=[{"revision_number": 0, "score": 0, "decision": "REVIEW_FAILED"}],
        )
    )
    assert legacy_session.final_status == "REVIEW_FAILED"
    assert legacy_result.final_status == "REVIEW_FAILED"
    assert _persisted_result_to_schema(legacy_session, legacy_result).approved is False

    # In-memory repository persists literal REVIEW_FAILED with approved=False
    mem = InMemoryResearchRepository()
    mem_session = mem.create_session(
        user, SESSION_A, "Grid storage", "completed", "2026-12-21T00:00:00Z", stage="REVIEW_FAILED"
    )
    mem.update_session(
        user,
        SESSION_A,
        {"final_status": "REVIEW_FAILED", "error_message": "REVIEW_FAILED: transient 503"},
    )
    mem_res = mem.upsert_result(
        user,
        SESSION_A,
        {
            "report_markdown": "## Executive Summary\nUnapproved draft.",
            "review_feedback": "Review Status: REVIEW_FAILED",
            "final_status": "REVIEW_FAILED",
            "review_score": 0,
            "review_history": [{"revision_number": 0, "score": 0, "decision": "REVIEW_FAILED"}],
        },
    )
    assert mem_session.final_status == "REVIEW_FAILED"
    assert mem_res.final_status == "REVIEW_FAILED"
    schema = _persisted_result_to_schema(mem_session, mem_res)
    assert schema.approved is False
    assert "Unapproved draft." in schema.report


def test_postgrest_search_escaping_neutralizes_special_characters() -> None:
    assert _escape_postgrest_ilike("sodium-ion batteries") == "sodium-ion batteries"
    assert _escape_postgrest_ilike("50% efficiency") == "50\\% efficiency"
    assert _escape_postgrest_ilike("a_b\\c") == "a\\_b\\\\c"
    assert _escape_postgrest_ilike("foo*),or(user_id.eq.other") == "foo or user\\_id.eq.other"
    assert _escape_postgrest_ilike("***,()") == ""

    mock_http = MagicMock()
    mock_http.request.return_value = _response(200, [], headers={"content-range": "*/0"})
    repo = SupabaseResearchRepository(_settings, http_client=mock_http)
    user = AuthenticatedUser(user_id=USER_A, email="a@example.com", access_token="tok")

    # Wildcard/delimiter-only search returns empty safely without unconstrained query
    rows, total = repo.list_sessions(user, q="***,()")
    assert rows == []
    assert total == 0
    mock_http.request.assert_not_called()

    # Special chars cannot break PostgREST filter syntax
    repo.list_sessions(user, q="50% *foo*,or(user_id.eq.other)")
    topic_filter = mock_http.request.call_args.kwargs["params"]["topic"]
    assert topic_filter == "ilike.*50\\% foo or user\\_id.eq.other*"
    inner = topic_filter[len("ilike.*") : -1]
    assert "*" not in inner
    assert "," not in inner
    assert "(" not in inner
    assert ")" not in inner


def test_manager_prunes_oldest_terminal_jobs_while_keeping_repository_reads() -> None:
    """Bounded in-memory cache evicts oldest terminal jobs without losing persisted history."""
    from app.api.manager import ResearchJob, ResearchJobManager

    repo = InMemoryResearchRepository()
    mgr = ResearchJobManager(
        settings_loader=lambda: _settings(with_service_role=False),
        repository=repo,
        max_retained_jobs=2,
    )
    user = AuthenticatedUser(user_id=USER_A, email="a@example.com", access_token="tok-a")
    ids = [
        "10000000-0000-4000-8000-000000000001",
        "10000000-0000-4000-8000-000000000002",
        "10000000-0000-4000-8000-000000000003",
        "10000000-0000-4000-8000-000000000004",
    ]
    for idx, rid in enumerate(ids):
        ts = f"2026-12-21T00:00:0{idx}Z"
        repo.create_session(user, rid, f"Topic {idx}", "completed", ts, stage="COMPLETED")
        repo.upsert_result(
            user,
            rid,
            {
                "report_markdown": f"Report {idx}",
                "final_status": "APPROVED",
                "review_score": 9,
            },
        )
        mgr._jobs[rid] = ResearchJob(
            research_id=rid,
            user=user,
            topic=f"Topic {idx}",
            state={},  # type: ignore[arg-type]
            created_at=ts,
            updated_at=ts,
            completed_at=ts,
            status="completed",
            stage="COMPLETED",
        )

    pruned = mgr._prune_terminal_jobs_locked()
    assert pruned == 2
    assert set(mgr._jobs.keys()) == {ids[2], ids[3]}

    # Evicted sessions remain seamlessly readable from persistent repository
    old_status = mgr.get_status(ids[0], user)
    assert old_status.status == "completed"
    old_result = mgr.get_result(ids[0], user)
    assert old_result.report == "Report 0"


def test_cors_origins_strip_trailing_slashes_and_respect_max_concurrent_jobs() -> None:
    """create_app strips trailing slashes from CORS_ORIGINS and honors MAX_CONCURRENT_JOBS."""
    from fastapi.middleware.cors import CORSMiddleware
    from app.api.main import create_app

    def _custom_settings() -> Settings:
        return Settings(
            google_api_key="fake-google-key",
            tavily_api_key="fake-tavily-key",
            llm_model="gemini-2.5-flash",
            supabase_url="https://proj.supabase.co",
            supabase_anon_key="fake-anon-key",
            cors_origins="https://app.example.com/ , http://localhost:3000/",
            max_concurrent_jobs=5,
        )

    app = create_app(settings_loader=_custom_settings, repository=InMemoryResearchRepository())
    assert app.state.job_manager._max_concurrent_jobs == 5
    cors_mw = next(m for m in app.user_middleware if m.cls is CORSMiddleware)
    assert cors_mw.kwargs["allow_origins"] == [
        "https://app.example.com",
        "http://localhost:3000",
    ]

