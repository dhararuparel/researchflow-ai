"""Writer agent: generates initial reports and revises drafts from Reviewer feedback."""

from __future__ import annotations

import logging
from typing import Any, Callable

from langchain_core.messages import HumanMessage, SystemMessage

from app.agents import (
    AgentExecutionError,
    create_gemini_llm,
    extract_text_content,
    format_sources_for_prompt,
    invoke_llm_with_retry,
    sanitize_agent_error,
)
from app.config import Settings
from app.graph.state import AgentState

logger = logging.getLogger(__name__)

WRITER_SYSTEM_PROMPT = """You are the Writer agent in ResearchFlow AI.
Your job is to write a clear, professional, evidence-grounded research report based STRICTLY on the provided sources.

Rules you must follow:
1. Use ONLY facts, numbers, and claims present in the retrieved sources below.
2. Include source URLs directly inline near the relevant findings (for example: ([Source Title](https://...))).
3. NEVER invent statistics, facts, quotes, dates, or references.
4. If the retrieved sources do not cover a point or provide limited detail, explicitly state that evidence is insufficient rather than filling gaps from memory.
5. Structure the report in Markdown using EXACTLY these sections:
   - ## Executive Summary
   - ## Introduction
   - ## Key Findings
   - ## Detailed Analysis
   - ## Challenges and Limitations
   - ## Conclusion
   - ## References
6. In ## References, list only the retrieved sources with their titles and URLs.
"""

WRITER_REVISION_SYSTEM_PROMPT = """You are the Writer agent in ResearchFlow AI performing a targeted revision.
You must improve your previous research report based on the Reviewer's feedback while remaining STRICTLY grounded in the retrieved sources.

Revision rules:
1. Read the previous report and every item in the Reviewer's feedback carefully.
2. Preserve accurate, well-cited information from the previous report.
3. Remove or correct any unsupported, exaggerated, or contradictory claims identified in the feedback.
4. Improve inline source URL citations near relevant findings and ensure all cited sources appear in ## References.
5. NEVER invent new sources, URLs, statistics, or facts outside the retrieved sources.
6. Keep all seven required Markdown sections:
   - ## Executive Summary
   - ## Introduction
   - ## Key Findings
   - ## Detailed Analysis
   - ## Challenges and Limitations
   - ## Conclusion
   - ## References
7. Return the COMPLETE revised report, not a list of diffs or edits.
"""


def _build_insufficient_evidence_report(topic: str) -> str:
    """Return a structured report explicitly stating that no sources were retrieved."""
    return (
        f"# Research Report: {topic}\n\n"
        "## Executive Summary\n"
        f"Insufficient evidence: No web sources were retrieved for \"{topic}\". "
        "Because ResearchFlow AI only reports verified evidence from retrieved sources, "
        "no factual findings can be presented.\n\n"
        "## Introduction\n"
        f"This report examines the topic \"{topic}\". Web search returned zero usable sources.\n\n"
        "## Key Findings\n"
        "- Insufficient evidence: No retrieved sources were available to establish key findings.\n\n"
        "## Detailed Analysis\n"
        "Detailed analysis cannot be performed without retrieved source material. "
        "Try refining or broadening the research topic and running the search again.\n\n"
        "## Challenges and Limitations\n"
        "- Zero search results were returned for the query, preventing evidence-based synthesis.\n\n"
        "## Conclusion\n"
        "No conclusions can be drawn due to insufficient retrieved evidence.\n\n"
        "## References\n"
        "No references retrieved.\n"
    )


def run_writer(
    state: AgentState,
    settings: Settings,
    *,
    llm: Any | None = None,
    sleep_fn: Callable[[float], None] | None = None,
) -> dict[str, Any]:
    """Generate an initial report or revise an existing draft based on Reviewer feedback."""
    topic = state.get("topic", "").strip()
    sources = state.get("sources") or []
    existing_report = (state.get("report") or "").strip()
    revision_feedback = (state.get("revision_feedback") or "").strip()
    current_revision = int(state.get("revision_count") or 0)

    if not topic:
        raise AgentExecutionError("Cannot write a report without a research topic.")

    is_revision = current_revision > 0 or bool(existing_report and revision_feedback)
    next_revision_count = current_revision + 1 if is_revision else 0

    if is_revision:
        logger.info("[WRITER] Revising report (revision #%d)", next_revision_count)
    else:
        logger.info("[WRITER] Generating initial report")

    if not sources:
        return {
            "report": _build_insufficient_evidence_report(topic),
            "revision_count": next_revision_count,
        }

    evidence_text = format_sources_for_prompt(sources)

    if is_revision:
        feedback_text = revision_feedback or (
            "No specific feedback provided; improve citation coverage, completeness, "
            "and strict grounding in the retrieved sources."
        )
        system_prompt = WRITER_REVISION_SYSTEM_PROMPT
        human_prompt = (
            f"Research Topic: {topic}\n\n"
            f"Retrieved Sources:\n{evidence_text}\n\n"
            f"Previous Report:\n{existing_report or 'No previous draft provided.'}\n\n"
            f"Reviewer Revision Feedback:\n{feedback_text}\n\n"
            "Write the complete revised research report addressing the feedback above "
            "using only the retrieved sources."
        )
    else:
        system_prompt = WRITER_SYSTEM_PROMPT
        human_prompt = (
            f"Research Topic: {topic}\n\n"
            f"Retrieved Sources:\n{evidence_text}\n\n"
            "Write the complete structured research report using only the evidence above."
        )

    try:
        model = llm or create_gemini_llm(settings)
    except Exception as exc:
        raise sanitize_agent_error(exc, settings, "Writer") from exc

    retry_kwargs = {"sleep_fn": sleep_fn} if sleep_fn is not None else {}
    response = invoke_llm_with_retry(
        model,
        [
            SystemMessage(content=system_prompt),
            HumanMessage(content=human_prompt),
        ],
        settings,
        "Writer",
        **retry_kwargs,
    )

    report = extract_text_content(getattr(response, "content", response))
    if not report:
        raise AgentExecutionError("Writer received an empty response from the language model.")

    return {
        "report": report,
        "revision_count": next_revision_count,
    }


def create_writer_node(
    settings: Settings,
    *,
    llm: Any | None = None,
) -> Callable[[AgentState], dict[str, Any]]:
    """Build a LangGraph node callable for the Writer agent."""

    def writer_node(state: AgentState) -> dict[str, Any]:
        return run_writer(state, settings, llm=llm)

    return writer_node
