-- ResearchFlow AI Phase 5 Migration: Recovery Columns, Lifecycle Stages, and Authenticated Grants
-- Apply AFTER supabase/migrations/001_phase4_schema.sql.
-- Never disables RLS and grants zero privileges to anon or public.

-- ---------------------------------------------------------------------------
-- 1. Extend research_sessions for evidence preservation & generation retry
-- ---------------------------------------------------------------------------

ALTER TABLE public.research_sessions
    ADD COLUMN IF NOT EXISTS stage TEXT NOT NULL DEFAULT 'QUEUED',
    ADD COLUMN IF NOT EXISTS saved_sources JSONB NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS evidence_saved BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS retry_count INTEGER NOT NULL DEFAULT 0;

ALTER TABLE public.research_sessions
    DROP CONSTRAINT IF EXISTS chk_research_sessions_stage;
ALTER TABLE public.research_sessions
    ADD CONSTRAINT chk_research_sessions_stage CHECK (
        stage IN (
            'QUEUED',
            'RESEARCHING',
            'EVIDENCE_SAVED',
            'GENERATING',
            'REVIEWING',
            'COMPLETED',
            'FAILED',
            'REVIEW_FAILED',
            'CANCELLED',
            'INTERRUPTED'
        )
    );

ALTER TABLE public.research_sessions
    DROP CONSTRAINT IF EXISTS chk_research_sessions_retry_count;
ALTER TABLE public.research_sessions
    ADD CONSTRAINT chk_research_sessions_retry_count CHECK (retry_count >= 0);

-- Allow REVIEW_FAILED explicitly on final_status without altering existing APPROVED/NEEDS_REVISION semantics.
ALTER TABLE public.research_sessions
    DROP CONSTRAINT IF EXISTS research_sessions_final_status_check;
ALTER TABLE public.research_sessions
    ADD CONSTRAINT research_sessions_final_status_check CHECK (
        final_status IS NULL OR final_status IN ('APPROVED', 'NEEDS_REVISION', 'REVIEW_FAILED')
    );

ALTER TABLE public.research_results
    DROP CONSTRAINT IF EXISTS research_results_final_status_check;
ALTER TABLE public.research_results
    ADD CONSTRAINT research_results_final_status_check CHECK (
        final_status IN ('APPROVED', 'NEEDS_REVISION', 'REVIEW_FAILED')
    );

-- ---------------------------------------------------------------------------
-- 2. Explicit table privileges for authenticated users ONLY (RLS stays enforced)
-- ---------------------------------------------------------------------------

GRANT USAGE ON SCHEMA public TO authenticated;

GRANT SELECT, INSERT, UPDATE
    ON TABLE public.profiles
    TO authenticated;

GRANT SELECT, INSERT, UPDATE, DELETE
    ON TABLE public.research_sessions
    TO authenticated;

GRANT SELECT, INSERT, UPDATE, DELETE
    ON TABLE public.research_results
    TO authenticated;

GRANT SELECT, INSERT, DELETE
    ON TABLE public.research_events
    TO authenticated;
