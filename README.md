# ResearchFlow AI

ResearchFlow AI is a full-stack multi-agent AI research platform powered by **LangGraph**, **Google Gemini**, **Tavily Search**, **FastAPI**, and **Next.js**. A user submits a research topic, watches three specialized agents collaborate in real time via Server-Sent Events (SSE), and receives an evidence-grounded Markdown report with source URLs, deterministic citation checks, and structured review history.

## Architecture

```mermaid
flowchart LR
    UI["Next.js Web Dashboard (Port 3000)"] -- "POST /api/research & GET /stream (SSE)" --> API["FastAPI Backend (Port 8000)"]
    API --> JM["Isolated Per-Request Job Manager"]
    JM --> LG["LangGraph StateGraph"]
    subgraph Agents["Three-Agent Workflow (Max 2 Revisions)"]
        R["1. Researcher (Tavily Search)"] --> W["2. Writer (Gemini Report)"]
        W --> V["3. Reviewer (Citation Check + Gemini)"]
        V -- "NEEDS_REVISION & rev < 2" --> W
    end
    LG --> Agents
```

### Three-Agent Workflow (Strictly 3 Agents)

1. **Researcher (`backend/app/agents/researcher.py`)**: Queries Tavily Search (`max_results=5`) and normalizes source titles, URLs, snippets, and relevance scores.
2. **Writer (`backend/app/agents/writer.py`)**: Uses Gemini (`langchain-google-genai`) to write a 7-section Markdown report grounded strictly in retrieved evidence, and revises drafts from Reviewer feedback when routed back.
3. **Reviewer (`backend/app/agents/reviewer.py` + `backend/app/tools/validation.py`)**: Runs deterministic HTTP/HTTPS URL and citation-coverage checks, evaluates consistency/completeness/clarity/unsupported claims via Gemini, records `review_history`, and routes `APPROVED` or `NEEDS_REVISION` (capped at 2 revisions).

## Tech Stack

- **Backend:** Python 3.11+, LangGraph, LangChain, `langchain-google-genai`, `tavily-python`, FastAPI, Uvicorn, Pydantic, `python-dotenv`, pytest
- **Frontend:** Next.js 15 (App Router), TypeScript, Tailwind CSS, Lucide React, `react-markdown`, `remark-gfm`, Fetch API, `EventSource` (SSE)

## Prerequisites

- Python 3.11+
- Node.js 20+ and npm
- A Google Gemini API key (`GOOGLE_API_KEY`)
- A Tavily Search API key (`TAVILY_API_KEY`)

## Environment Configuration

1. **Backend (`backend/.env`):**
   Copy `backend/.env.example` to `backend/.env` and set:
   ```env
   GOOGLE_API_KEY=your_google_api_key
   TAVILY_API_KEY=your_tavily_api_key
   LLM_MODEL=gemini-2.5-flash
   ```
2. **Frontend (`frontend/.env.local`, optional):**
   Copy `frontend/.env.example` to `frontend/.env.local` (defaults to `http://localhost:8000`):
   ```env
   NEXT_PUBLIC_API_BASE_URL=http://localhost:8000
   ```

Never commit `.env` or `.env.local` files.

## Backend Setup & Run

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.api.main:app --reload --port 8000
```

### CLI Mode (Preserved)

The Phase 1–2 command-line workflow remains independently runnable:

```powershell
cd backend
.\.venv\Scripts\activate
python main.py
```

## Frontend Setup & Run

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:3000` in your browser.

## API Endpoints

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/api/health` | Service status, configured model, key readiness, and active job count |
| `POST` | `/api/research` | Validate topic (`3–300` chars) and enqueue an isolated research job |
| `GET` | `/api/research/{research_id}/status` | Current job lifecycle, per-agent states, revision count, and score |
| `GET` | `/api/research/{research_id}/stream` | Live SSE event stream with `Last-Event-ID` / `last_event_id` replay and heartbeats |
| `GET` | `/api/research/{research_id}/result` | Final report, retrieved sources, review history, and citation validation summary |
| `POST` | `/api/research/{research_id}/cancel` | Request cancellation of an active research job |

## Testing Instructions

- **Backend tests (all external Gemini/Tavily calls mocked):**
  ```powershell
  cd backend
  .\.venv\Scripts\pytest.exe -v
  ```
- **Frontend type-check, lint, and production build:**
  ```powershell
  cd frontend
  npx tsc --noEmit
  npm run lint
  npm run build
  ```

## Known Limitations

- **In-memory job store & temporary session history:** Active jobs live in FastAPI memory and UI session history is stored only in `sessionStorage` (no database or cross-device persistence in Phase 3).
- **Bounded 2-revision cap:** Workflows still unapproved after 2 revisions conclude with `NEEDS_REVISION`.
- **Verification scope:** Deterministic URL checks confirm syntax and link matching against Tavily results, and LLM review checks alignment against retrieved snippets; neither independently fetches full webpages or proves real-world factual truth.
- **No authentication:** Phase 3 runs as a local single-workspace development app with concurrency capped at 3 simultaneous jobs.
