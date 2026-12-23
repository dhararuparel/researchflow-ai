-- ResearchFlow AI Phase 4 Schema & Row Level Security (RLS)
-- Apply in Supabase SQL Editor or via Supabase CLI migrations.

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- ---------------------------------------------------------------------------
-- 1. Tables
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS public.profiles (
    id UUID PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    display_name TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.research_sessions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    topic TEXT NOT NULL CHECK (char_length(btrim(topic)) BETWEEN 3 AND 300),
    status TEXT NOT NULL CHECK (
        status IN ('queued', 'running', 'completed', 'failed', 'cancelled', 'interrupted')
    ),
    final_status TEXT NULL CHECK (
        final_status IS NULL OR final_status IN ('APPROVED', 'NEEDS_REVISION')
    ),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    started_at TIMESTAMPTZ NULL,
    completed_at TIMESTAMPTZ NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    error_message TEXT NULL
);

CREATE TABLE IF NOT EXISTS public.research_results (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    research_id UUID NOT NULL UNIQUE REFERENCES public.research_sessions(id) ON DELETE CASCADE,
    sources JSONB NOT NULL DEFAULT '[]'::jsonb,
    report_markdown TEXT NOT NULL DEFAULT '',
    review_score NUMERIC(4, 2) NULL CHECK (
        review_score IS NULL OR (review_score >= 0 AND review_score <= 10)
    ),
    review_feedback TEXT NOT NULL DEFAULT '',
    source_validation JSONB NOT NULL DEFAULT '{}'::jsonb,
    final_status TEXT NOT NULL CHECK (final_status IN ('APPROVED', 'NEEDS_REVISION')),
    revision_count INTEGER NOT NULL DEFAULT 0 CHECK (revision_count >= 0 AND revision_count <= 2),
    review_history JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.research_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    research_id UUID NOT NULL REFERENCES public.research_sessions(id) ON DELETE CASCADE,
    sequence_number INTEGER NOT NULL CHECK (sequence_number >= 1),
    event_type TEXT NOT NULL,
    event_data JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_research_events_seq UNIQUE (research_id, sequence_number)
);

-- ---------------------------------------------------------------------------
-- 2. Indexes
-- ---------------------------------------------------------------------------

CREATE INDEX IF NOT EXISTS idx_research_sessions_user_created
    ON public.research_sessions (user_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_research_sessions_user_status
    ON public.research_sessions (user_id, status);

CREATE INDEX IF NOT EXISTS idx_research_events_research_seq
    ON public.research_events (research_id, sequence_number ASC);

-- ---------------------------------------------------------------------------
-- 3. Automatic updated_at & profile creation triggers
-- ---------------------------------------------------------------------------

CREATE OR REPLACE FUNCTION public.set_updated_at()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_profiles_updated_at ON public.profiles;
CREATE TRIGGER trg_profiles_updated_at
    BEFORE UPDATE ON public.profiles
    FOR EACH ROW
    EXECUTE FUNCTION public.set_updated_at();

DROP TRIGGER IF EXISTS trg_research_sessions_updated_at ON public.research_sessions;
CREATE TRIGGER trg_research_sessions_updated_at
    BEFORE UPDATE ON public.research_sessions
    FOR EACH ROW
    EXECUTE FUNCTION public.set_updated_at();

DROP TRIGGER IF EXISTS trg_research_results_updated_at ON public.research_results;
CREATE TRIGGER trg_research_results_updated_at
    BEFORE UPDATE ON public.research_results
    FOR EACH ROW
    EXECUTE FUNCTION public.set_updated_at();

CREATE OR REPLACE FUNCTION public.handle_new_user()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
    INSERT INTO public.profiles (id, display_name)
    VALUES (
        NEW.id,
        COALESCE(
            NULLIF(BTRIM(NEW.raw_user_meta_data->>'display_name'), ''),
            split_part(COALESCE(NEW.email, ''), '@', 1),
            'Researcher'
        )
    )
    ON CONFLICT (id) DO NOTHING;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;
CREATE TRIGGER on_auth_user_created
    AFTER INSERT ON auth.users
    FOR EACH ROW
    EXECUTE FUNCTION public.handle_new_user();

-- ---------------------------------------------------------------------------
-- 4. Row Level Security (RLS)
-- ---------------------------------------------------------------------------

ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.profiles FORCE ROW LEVEL SECURITY;

ALTER TABLE public.research_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.research_sessions FORCE ROW LEVEL SECURITY;

ALTER TABLE public.research_results ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.research_results FORCE ROW LEVEL SECURITY;

ALTER TABLE public.research_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.research_events FORCE ROW LEVEL SECURITY;

-- Profiles policies
DROP POLICY IF EXISTS "Users can view own profile" ON public.profiles;
CREATE POLICY "Users can view own profile"
    ON public.profiles FOR SELECT
    USING (auth.uid() = id);

DROP POLICY IF EXISTS "Users can insert own profile" ON public.profiles;
CREATE POLICY "Users can insert own profile"
    ON public.profiles FOR INSERT
    WITH CHECK (auth.uid() = id);

DROP POLICY IF EXISTS "Users can update own profile" ON public.profiles;
CREATE POLICY "Users can update own profile"
    ON public.profiles FOR UPDATE
    USING (auth.uid() = id)
    WITH CHECK (auth.uid() = id);

-- Research sessions policies
DROP POLICY IF EXISTS "Users can read own research sessions" ON public.research_sessions;
CREATE POLICY "Users can read own research sessions"
    ON public.research_sessions FOR SELECT
    USING (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users can create own research sessions" ON public.research_sessions;
CREATE POLICY "Users can create own research sessions"
    ON public.research_sessions FOR INSERT
    WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users can update own research sessions" ON public.research_sessions;
CREATE POLICY "Users can update own research sessions"
    ON public.research_sessions FOR UPDATE
    USING (auth.uid() = user_id)
    WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users can delete own research sessions" ON public.research_sessions;
CREATE POLICY "Users can delete own research sessions"
    ON public.research_sessions FOR DELETE
    USING (auth.uid() = user_id);

-- Research results policies (scoped via parent session ownership)
DROP POLICY IF EXISTS "Users can read own research results" ON public.research_results;
CREATE POLICY "Users can read own research results"
    ON public.research_results FOR SELECT
    USING (
        EXISTS (
            SELECT 1
            FROM public.research_sessions s
            WHERE s.id = research_results.research_id
              AND s.user_id = auth.uid()
        )
    );

DROP POLICY IF EXISTS "Users can insert own research results" ON public.research_results;
CREATE POLICY "Users can insert own research results"
    ON public.research_results FOR INSERT
    WITH CHECK (
        EXISTS (
            SELECT 1
            FROM public.research_sessions s
            WHERE s.id = research_results.research_id
              AND s.user_id = auth.uid()
        )
    );

DROP POLICY IF EXISTS "Users can update own research results" ON public.research_results;
CREATE POLICY "Users can update own research results"
    ON public.research_results FOR UPDATE
    USING (
        EXISTS (
            SELECT 1
            FROM public.research_sessions s
            WHERE s.id = research_results.research_id
              AND s.user_id = auth.uid()
        )
    )
    WITH CHECK (
        EXISTS (
            SELECT 1
            FROM public.research_sessions s
            WHERE s.id = research_results.research_id
              AND s.user_id = auth.uid()
        )
    );

DROP POLICY IF EXISTS "Users can delete own research results" ON public.research_results;
CREATE POLICY "Users can delete own research results"
    ON public.research_results FOR DELETE
    USING (
        EXISTS (
            SELECT 1
            FROM public.research_sessions s
            WHERE s.id = research_results.research_id
              AND s.user_id = auth.uid()
        )
    );

-- Research events policies (scoped via parent session ownership)
DROP POLICY IF EXISTS "Users can read own research events" ON public.research_events;
CREATE POLICY "Users can read own research events"
    ON public.research_events FOR SELECT
    USING (
        EXISTS (
            SELECT 1
            FROM public.research_sessions s
            WHERE s.id = research_events.research_id
              AND s.user_id = auth.uid()
        )
    );

DROP POLICY IF EXISTS "Users can insert own research events" ON public.research_events;
CREATE POLICY "Users can insert own research events"
    ON public.research_events FOR INSERT
    WITH CHECK (
        EXISTS (
            SELECT 1
            FROM public.research_sessions s
            WHERE s.id = research_events.research_id
              AND s.user_id = auth.uid()
        )
    );

DROP POLICY IF EXISTS "Users can delete own research events" ON public.research_events;
CREATE POLICY "Users can delete own research events"
    ON public.research_events FOR DELETE
    USING (
        EXISTS (
            SELECT 1
            FROM public.research_sessions s
            WHERE s.id = research_events.research_id
              AND s.user_id = auth.uid()
        )
    );
