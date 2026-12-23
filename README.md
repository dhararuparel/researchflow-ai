# ResearchFlow AI

ResearchFlow AI is a multi-user, full-stack AI research platform built with **LangGraph**, **Google Gemini 2.5 Flash**, **Tavily Search**, **FastAPI**, **Next.js 15**, and **Supabase** (Auth + PostgreSQL + Row Level Security). Users sign in, submit research topics, watch **three specialized AI agents** collaborate in real time over authenticated Server-Sent Events (SSE), recover failed generation runs without repeating web searches, and revisit persistent reports, citations, and revision histories.

## Key Features

- **Strictly three-agent LangGraph workflow** with bounded conditional revision (maximum **2** content revision loops).
- **Real-time authenticated SSE streaming** (`fetch()` + `ReadableStream`, `Authorization: Bearer <token>`, `Last-Event-ID` replay, 15s keep-alive heartbeats).
- **Supabase Auth & PostgreSQL persistence** with `ENABLE` + `FORCE ROW LEVEL SECURITY` on all tables and cross-user isolation (`404` on unowned resources).
- **Evidence-preserving recovery (Phase 5):** Tavily search evidence (`saved_sources`, `evidence_saved`) is saved before generation so transient Gemini `503`/`429` or server restarts can resume via **Retry Generation** without calling Tavily again.
- **Honest review failure handling:** Exhausted Reviewer retries preserve the Writer's report as `REVIEW_FAILED` with `approved = false` (never falsely approved).
- **Modern responsive dashboard:** Cohesive Geist typography, sticky desktop navigation, mobile drawer navigation, report reader with Copy/Download `.md`, citation validation metrics, and session history search/filter/pagination.

## Architecture

```mermaid
flowchart LR
    B["User Browser"] --> V["Vercel — Next.js 15 + Supabase Auth"]
    V -- "Bearer JWT + Fetch SSE" --> R["Render — FastAPI + LangGraph (1 Worker)"]
    R -- "User JWT (RLS Enforced)" --> S["Supabase — Auth + PostgreSQL"]
    R --> G["Google Gemini 2.5 Flash"]
    R --> T["Tavily Search API"]
```

### Three-Agent Workflow

```text
START → Researcher → Writer → Reviewer → Conditional Revision → END
```

1. **Researcher** (`backend/app/agents/researcher.py`): Queries Tavily Search (`max_results=5`) and stores source titles, URLs, snippets, and relevance scores.
2. **Writer** (`backend/app/agents/writer.py`): Generates structured 7-section Markdown reports grounded strictly in retrieved sources using Gemini, and performs targeted revisions from Reviewer feedback.
3. **Reviewer** (`backend/app/agents/reviewer.py` + `backend/app/tools/validation.py`): Runs deterministic HTTP/HTTPS URL and citation-coverage validation, evaluates consistency/completeness/clarity/unsupported claims via Gemini JSON output, appends to `review_history`, and routes:
   - `APPROVED` → `END`
   - `REVIEW_FAILED` → `END` (report preserved as unapproved)
   - `NEEDS_REVISION` with `revision_count < 2` → `Writer` (hard ceiling of **2** revision loops)
   - `NEEDS_REVISION` with `revision_count >= 2` → `END`

Generation recovery (`build_resume_workflow`) skips **Researcher** and starts at `START → Writer → Reviewer → Conditional Revision → END` using persisted `saved_sources`.

## Tech Stack

| Layer | Technologies |
| --- | --- |
| AI / Orchestration | Python 3.11, LangGraph, LangChain, Google Gemini 2.5 Flash (`langchain-google-genai`), Tavily Search (`tavily-python`) |
| Backend API | FastAPI, Uvicorn, Pydantic v2, `httpx`, `PyJWT[crypto]` |
| Frontend | Next.js 15.5 (App Router, Turbopack), React 19, TypeScript, Tailwind CSS v4, Geist Font, Lucide Icons, `react-markdown` + `remark-gfm` |
| Auth & Database | Supabase Auth (`@supabase/ssr`, `@supabase/supabase-js`), PostgreSQL with forced RLS |
| Testing | `pytest`, Node built-in test runner (`node --test`), ESLint, TypeScript |
| Deployment | Render (FastAPI backend), Vercel (Next.js frontend), Supabase (Auth + DB) |

## Project Directory Structure

```text
researchflow-ai/
├── backend/
│   ├── app/
│   │   ├── agents/          # researcher.py, writer.py, reviewer.py, retry helper
│   │   ├── api/             # main.py, routes.py, auth.py, manager.py, repository.py, schemas.py
│   │   ├── graph/           # state.py, workflow.py (full & resume LangGraph workflows)
│   │   ├── tools/           # validation.py (deterministic URL & citation checks)
│   │   └── config.py        # Settings loader & secret redaction
│   ├── tests/               # 53 mocked pytest tests (auth, RLS, retries, recovery, security)
│   ├── main.py              # CLI mode entry point
│   ├── requirements.txt
│   └── .env.example
├── frontend/
│   ├── app/                 # /, /history, /profile, /research/[id], /login, /register, /forgot-password, /reset-password, /auth/callback
│   ├── components/          # agents/, auth/, dashboard/, report/, research/, ui/
│   ├── lib/                 # api.ts, types.ts, utils.ts, supabase/
│   ├── tests/               # phase4.test.mjs, phase5.test.mjs
│   ├── middleware.ts        # Server-side Supabase route protection
│   ├── vercel.json          # Security response headers
│   ├── package.json
│   └── .env.example
├── supabase/
│   └── migrations/
│       ├── 001_phase4_schema.sql
│       └── 002_phase5_recovery_and_grants.sql
├── render.yaml              # Render web service blueprint (1 instance / 1 worker)
└── README.md
```

## Local Installation

### Prerequisites
- Python **3.11**
- Node.js **20+** and `npm`
- API keys for Google Gemini and Tavily Search
- A Supabase project (for authentication and PostgreSQL persistence)

### 1. Backend Setup
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
```

### 2. Frontend Setup
```powershell
cd frontend
npm install
Copy-Item .env.example .env.local
```

## Environment Variable Setup

Never commit `.env`, `.env.local`, or real secrets.

### Backend (`backend/.env`)
```env
GOOGLE_API_KEY=
TAVILY_API_KEY=
LLM_MODEL=gemini-2.5-flash

SUPABASE_URL=
SUPABASE_ANON_KEY=
# Backend-only admin key (NEVER expose to frontend).
# Required ONLY for startup interrupted-job recovery and ownership-verified mid-job 401 fallback.
SUPABASE_SERVICE_ROLE_KEY=
# Optional: legacy HS256 JWT verification only.
# NOT required when Supabase signs ES256/RS256 tokens verified via JWKS.
SUPABASE_JWT_SECRET=
SUPABASE_JWT_AUDIENCE=authenticated
# Optional override if JWKS URL differs from {SUPABASE_URL}/auth/v1/.well-known/jwks.json
SUPABASE_JWKS_URL=
# Optional direct DB connection string for admin/migration tooling
DATABASE_URL=

CORS_ORIGINS=http://localhost:3000,http://127.0.0.1:3000
MAX_CONCURRENT_JOBS=3
```

### Frontend (`frontend/.env.local`)
```env
NEXT_PUBLIC_API_BASE_URL=http://localhost:8000
NEXT_PUBLIC_SUPABASE_URL=
NEXT_PUBLIC_SUPABASE_ANON_KEY=
```

## Supabase Migrations & Security Setup

1. Open your Supabase Dashboard → **SQL Editor**.
2. Run [supabase/migrations/001_phase4_schema.sql](supabase/migrations/001_phase4_schema.sql) (creates `profiles`, `research_sessions`, `research_results`, `research_events`, triggers, indexes, and forced RLS policies).
3. Run [supabase/migrations/002_phase5_recovery_and_grants.sql](supabase/migrations/002_phase5_recovery_and_grants.sql) (adds `stage`, `saved_sources`, `evidence_saved`, `retry_count`, `REVIEW_FAILED` check constraints, and explicit DML grants to `authenticated` only).
4. Revoke excess non-DML default grants from `anon` and `authenticated` (`RLS` does not restrict `TRUNCATE`):
   ```sql
   REVOKE REFERENCES, TRIGGER, TRUNCATE
   ON TABLE
     public.profiles,
     public.research_sessions,
     public.research_results,
     public.research_events
   FROM anon, authenticated;
   ```
5. In **Authentication → URL Configuration**, set your Site URL and add Redirect URLs:
   - `http://localhost:3000/auth/callback`
   - `https://<your-vercel-domain>/auth/callback`

## Running Locally

**Terminal 1 — FastAPI Backend:**
```powershell
cd backend
.\.venv\Scripts\Activate.ps1
uvicorn app.api.main:app --reload --port 8000
```

**Terminal 2 — Next.js Frontend:**
```powershell
cd frontend
npm run dev
```

**Optional CLI Mode:**
```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python main.py
```

## Testing & Quality Checks

**Backend** (external APIs mocked):
```powershell
cd backend
.\.venv\Scripts\python.exe -m compileall app
.\.venv\Scripts\pytest.exe -q
```

**Frontend:**
```powershell
cd frontend
npm test
npx tsc --noEmit
npm run lint
npm run build
```

## API Endpoints Overview

| Method | Endpoint | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/api/health` | Public | Health check, model name, config/auth/DB readiness |
| `GET` | `/api/profile` | Bearer JWT | Fetch current user's profile |
| `PATCH` | `/api/profile` | Bearer JWT | Update display name |
| `POST` | `/api/research` | Bearer JWT | Validate topic (`3–300` chars) and start isolated run |
| `GET` | `/api/research` | Bearer JWT | Search (escaped `ilike`), filter, and paginate sessions |
| `GET` | `/api/research/{id}` | Bearer JWT | Session metadata + persisted result |
| `GET` | `/api/research/{id}/status` | Bearer JWT | Current/reconstructed status, stage, and agent states |
| `GET` | `/api/research/{id}/result` | Bearer JWT | Final report, sources, citation check, review history |
| `GET` | `/api/research/{id}/stream` | Bearer JWT | Authenticated SSE stream with `Last-Event-ID` replay |
| `POST` | `/api/research/{id}/retry` | Bearer JWT | Resume `Writer → Reviewer` from saved Tavily evidence |
| `POST` | `/api/research/{id}/cancel` | Bearer JWT | Cancel an active research job |
| `DELETE` | `/api/research/{id}` | Bearer JWT | Delete session and cascade results/events |

## Deployment (Render + Vercel + Supabase)

1. **Push to a Git remote** (e.g., GitHub) containing the committed repository.
2. **Supabase:** Confirm migrations `001` & `002`, the `REVOKE` statement above, and Auth redirect URLs are applied.
3. **Render (Backend):** Deploy using [render.yaml](render.yaml):
   - Start command: `uvicorn app.api.main:app --host 0.0.0.0 --port $PORT --timeout-keep-alive 75`
   - Health check path: `/api/health`
   - Keep **1 instance and 1 uvicorn worker** (in-memory job coordination is single-process).
   - Set required secrets in Render dashboard: `GOOGLE_API_KEY`, `TAVILY_API_KEY`, `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY`, and `CORS_ORIGINS` (your exact Vercel HTTPS origin). Set `SUPABASE_JWT_SECRET` only if legacy HS256 signing is enabled.
4. **Vercel (Frontend):** Import `frontend/` as the root directory (`frontend/vercel.json` sets security headers). Configure `NEXT_PUBLIC_API_BASE_URL` (your deployed Render HTTPS URL), `NEXT_PUBLIC_SUPABASE_URL`, and `NEXT_PUBLIC_SUPABASE_ANON_KEY`.

## External Dependencies & Provider Reliability

Google Gemini and Tavily Search are external third-party APIs and may experience transient `503` unavailability, `429` rate limits, quota exhaustion, or network timeouts:

- **Transient Gemini errors (`503`/`429`):** Automatically retried up to **3 attempts** with exponential backoff, jitter, `Retry-After` header support, and a 30-second total retry budget.
- **Permanent errors (`400`/`401`/`403`/`404`/`422`):** Fail fast without retrying, with secrets redacted from error messages.
- **Preserved evidence recovery:** If Writer or Reviewer fails after Tavily completes, `saved_sources` remain stored so users can trigger **Retry Generation** without spending another Tavily search.
- **Reviewer outages:** If Reviewer exhausts retries, the Writer's report is saved with `final_status = REVIEW_FAILED` and `approved = false`.

## Security Highlights

- JWT verification validates signature, `exp`, `iss`, `aud`, and UUID `sub` (supports JWKS `ES256`/`RS256` and optional legacy `HS256`).
- All user-scoped PostgREST operations send the user's JWT so PostgreSQL RLS enforces isolation.
- Service-role fallback (used solely if a user's JWT expires mid-background-job) **always** verifies `research_sessions` ownership (`id` AND `user_id`) before writing, strips immutable ownership fields (`id`, `user_id`, `created_at`), and never runs for reads, profile updates, session creation, or deletes.
- PostgREST `ilike` search queries escape `\`, `%`, `_`, and neutralize `,`, `(`, `)`, `*`.
- Frontend source never references `SUPABASE_SERVICE_ROLE_KEY` or passes tokens in SSE URL query strings.
- Unexpected worker exceptions redact API keys and bearer tokens before logging.

## Known Limitations

- **Single-process job coordination:** Active jobs and concurrency locks reside in one FastAPI process memory space (bounded terminal job cache retains active jobs + 50 recent terminal jobs; older runs stay readable from PostgreSQL). Horizontal scaling requires distributed locking/queueing (e.g., Postgres advisory locks or Redis).
- **Verification scope:** Deterministic citation checks verify HTTP/HTTPS URL syntax and matching against retrieved Tavily results; LLM review assesses snippet consistency only. Independent webpage fetching and primary-source fact-checking are not implemented.
