# ResearchFlow AI — Phase 2 (Bounded Revision Multi-Agent Backend)

ResearchFlow AI is a beginner-friendly, multi-agent AI research platform built with **LangGraph**, **LangChain**, **Google Gemini**, and the **Tavily Search API**. Given a research topic via the CLI, three specialized agents collaborate to retrieve web evidence, write a structured research report, evaluate quality and citation coverage, and automatically revise the report up to **2 times** when needed.

## Three-Agent Architecture

ResearchFlow AI uses **exactly three agents**:

1. **Researcher (`app/agents/researcher.py`)**
   - Queries the Tavily Search API for the user's topic (up to 5 results).
   - Normalizes each result into structured source data (`title`, `url`, `content`, `score`).
   - Handles empty search results and API errors cleanly without leaking credentials.

2. **Writer (`app/agents/writer.py`)**
   - Uses Gemini via `langchain-google-genai` (`LLM_MODEL`, defaulting to `gemini-2.5-flash`).
   - **Initial mode (`revision_count == 0`):** Drafts a complete 7-section Markdown report (`Executive Summary`, `Introduction`, `Key Findings`, `Detailed Analysis`, `Challenges and Limitations`, `Conclusion`, `References`) strictly from retrieved evidence with inline source URLs.
   - **Revision mode (`revision_count > 0` or reviewer feedback present):** Reads the previous report and Reviewer `revision_feedback`, corrects unsupported claims, improves citation coverage, and outputs a complete revised report while preserving verified facts.

3. **Reviewer (`app/agents/reviewer.py` + `app/tools/validation.py`)**
   - Runs deterministic URL and citation checks (`validate_sources`, `analyze_report_citations`) to detect empty/malformed URLs, unretrieved URLs in the report, missing `## References`, and citation coverage percentage.
   - Uses Gemini to evaluate factual consistency, citation coverage, relevance, completeness, clarity, and unsupported claims into a Pydantic `ReviewEvaluation`.
   - Enforces explicit approval rules (score alone never guarantees approval) and records every evaluation in `review_history`.
   - Explicitly notes that neither syntactic URL checks nor LLM review independently prove real-world factual accuracy.

## Workflow & Conditional Routing

The agents share `AgentState` (`topic`, `sources`, `report`, `review`, `approved`, `revision_count`, `max_revisions`, `revision_feedback`, `final_status`, `review_history`, `source_validation`) compiled in `app/graph/workflow.py`:

```mermaid
flowchart TD
    S(["START"]) --> R["Researcher (Tavily Search)"]
    R --> W["Writer (Initial or Revised Report)"]
    W --> V["Reviewer (Deterministic Checks + Gemini Evaluation)"]
    V --> C{"Conditional Decision"}
    C -- "approved == True" --> E(["END (APPROVED)"])
    C -- "approved == False and revision_count < max_revisions (2)" --> W
    C -- "revision_count >= max_revisions" --> E2(["END (NEEDS_REVISION)"])
```

- Initial Writer execution has `revision_count = 0` and does not count as a revision.
- Each rejected draft loops back to Writer (incrementing `revision_count`), strictly capped at `max_revisions = 2`.

## Technology Stack

- Python 3.11+
- LangGraph & LangChain
- `langchain-google-genai` (Gemini API)
- `tavily-python` (Tavily Search API)
- `python-dotenv`
- Pydantic
- pytest

## Installation & Configuration

From `backend/`:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Copy `.env.example` to `.env` and populate `GOOGLE_API_KEY`, `TAVILY_API_KEY`, and `LLM_MODEL` (default: `gemini-2.5-flash`). Never commit `.env` or share API keys.

## How to Run

From `backend/` (with `.venv` activated):

```powershell
python main.py
```

The CLI prints live `[RESEARCHER]`, `[WRITER]`, `[REVIEWER]`, and `[WORKFLOW]` progress traces, the final report, the review summary, and workflow execution metrics. Press `Ctrl+C` at any time to exit cleanly.

## How to Run Tests

All unit and workflow tests mock external Tavily and Gemini calls:

```powershell
pytest -v
```

## Known Limitations (Phase 2)

- **Bounded to 2 revisions:** Reports that still fail review after 2 revisions terminate with `NEEDS_REVISION` rather than continuing indefinitely.
- **Snippet-level retrieval:** Tavily returns up to 5 search snippets rather than full primary documents.
- **Verification scope:** URL validation checks link syntax and matching only, and LLM review checks alignment against retrieved snippets; neither independently proves factual truth.
- **CLI backend only:** No web frontend, database, or persistence layer is included in Phase 2.
