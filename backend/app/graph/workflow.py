"""LangGraph workflow with bounded conditional revision loop (max 2 revisions)."""

from __future__ import annotations

from typing import Any

from langgraph.graph import END, START, StateGraph

from app.agents.researcher import create_researcher_node
from app.agents.reviewer import create_reviewer_node
from app.agents.writer import create_writer_node
from app.config import Settings, load_settings
from app.graph.state import AgentState

DEFAULT_MAX_REVISIONS = 2


def create_initial_state(
    topic: str,
    *,
    max_revisions: int = DEFAULT_MAX_REVISIONS,
) -> AgentState:
    """Create the initial shared AgentState with sensible Phase 2 defaults."""
    bounded_max = max(0, min(int(max_revisions), DEFAULT_MAX_REVISIONS))
    return {
        "topic": topic.strip(),
        "sources": [],
        "report": "",
        "review": "",
        "approved": False,
        "revision_count": 0,
        "max_revisions": bounded_max,
        "revision_feedback": "",
        "final_status": "",
        "review_status": "",
        "review_history": [],
        "source_validation": {},
    }


def route_after_review(state: AgentState) -> str:
    """Decide whether to end the workflow or route back to Writer for revision.

    Routing rules:
    - If approved is True -> END
    - Elif review_status/final_status is REVIEW_FAILED -> END (preserve Writer report)
    - Elif revision_count < min(max_revisions, DEFAULT_MAX_REVISIONS) -> writer
    - Else -> END
    """
    if state.get("approved"):
        return END
    if (
        state.get("review_status") == "REVIEW_FAILED"
        or state.get("final_status") == "REVIEW_FAILED"
    ):
        return END

    revision_count = int(state.get("revision_count") or 0)
    raw_max = int(state.get("max_revisions", DEFAULT_MAX_REVISIONS))
    effective_max = max(0, min(raw_max, DEFAULT_MAX_REVISIONS))
    if revision_count < effective_max:
        return "writer"

    return END


def build_workflow(
    settings: Settings | None = None,
    *,
    tavily_client: Any | None = None,
    writer_llm: Any | None = None,
    reviewer_llm: Any | None = None,
):
    """Build and compile the Phase 2 three-agent LangGraph workflow.

    Graph topology:
        START -> researcher -> writer -> reviewer -> (approved or limit reached -> END | else -> writer)
    """
    runtime_settings = settings or load_settings()

    graph = StateGraph(AgentState)
    graph.add_node(
        "researcher",
        create_researcher_node(runtime_settings, tavily_client=tavily_client),
    )
    graph.add_node(
        "writer",
        create_writer_node(runtime_settings, llm=writer_llm),
    )
    graph.add_node(
        "reviewer",
        create_reviewer_node(runtime_settings, llm=reviewer_llm),
    )

    graph.add_edge(START, "researcher")
    graph.add_edge("researcher", "writer")
    graph.add_edge("writer", "reviewer")
    graph.add_conditional_edges(
        "reviewer",
        route_after_review,
        {
            "writer": "writer",
            END: END,
        },
    )

    return graph.compile()


def build_resume_workflow(
    settings: Settings | None = None,
    *,
    writer_llm: Any | None = None,
    reviewer_llm: Any | None = None,
):
    """Build and compile the generation-resume LangGraph workflow from saved evidence.

    Skips Researcher (Tavily) and starts directly at Writer -> Reviewer -> Conditional Revision.
    """
    runtime_settings = settings or load_settings()

    graph = StateGraph(AgentState)
    graph.add_node(
        "writer",
        create_writer_node(runtime_settings, llm=writer_llm),
    )
    graph.add_node(
        "reviewer",
        create_reviewer_node(runtime_settings, llm=reviewer_llm),
    )

    graph.add_edge(START, "writer")
    graph.add_edge("writer", "reviewer")
    graph.add_conditional_edges(
        "reviewer",
        route_after_review,
        {
            "writer": "writer",
            END: END,
        },
    )

    return graph.compile()


def run_research_workflow(
    topic: str,
    *,
    settings: Settings | None = None,
    max_revisions: int = DEFAULT_MAX_REVISIONS,
    tavily_client: Any | None = None,
    writer_llm: Any | None = None,
    reviewer_llm: Any | None = None,
) -> AgentState:
    """Invoke the three-agent research workflow programmatically for API or CLI callers."""
    cleaned_topic = topic.strip()
    if not cleaned_topic:
        raise ValueError("Research topic cannot be empty.")

    workflow = build_workflow(
        settings=settings,
        tavily_client=tavily_client,
        writer_llm=writer_llm,
        reviewer_llm=reviewer_llm,
    )
    return workflow.invoke(create_initial_state(cleaned_topic, max_revisions=max_revisions))
