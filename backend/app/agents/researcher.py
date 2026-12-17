"""Researcher agent: retrieves web evidence for the user's topic via Tavily."""

from __future__ import annotations

import logging
from typing import Any, Callable

from app.config import Settings, redact_secrets
from app.graph.state import AgentState
from app.tools import TavilySearchError, search_tavily

logger = logging.getLogger(__name__)

MAX_SEARCH_RESULTS = 5


def run_researcher(
    state: AgentState,
    settings: Settings,
    *,
    tavily_client: Any | None = None,
) -> dict[str, Any]:
    """Search the web for the topic in state and return structured source dictionaries."""
    topic = state.get("topic", "").strip()
    if not topic:
        raise TavilySearchError("Research topic cannot be empty.")

    logger.info("[RESEARCHER] Starting research for topic: %s", topic)

    try:
        sources = search_tavily(
            topic,
            settings.tavily_api_key,
            max_results=MAX_SEARCH_RESULTS,
            client=tavily_client,
        )
    except TavilySearchError:
        raise
    except Exception as exc:
        safe_msg = redact_secrets(str(exc), (settings.tavily_api_key,))
        raise TavilySearchError(f"Researcher failed: {safe_msg}") from exc

    logger.info("[RESEARCHER] Retrieved %d sources", len(sources))
    return {"sources": sources}


def create_researcher_node(
    settings: Settings,
    *,
    tavily_client: Any | None = None,
) -> Callable[[AgentState], dict[str, Any]]:
    """Build a LangGraph node callable for the Researcher agent."""

    def researcher_node(state: AgentState) -> dict[str, Any]:
        return run_researcher(state, settings, tavily_client=tavily_client)

    return researcher_node
