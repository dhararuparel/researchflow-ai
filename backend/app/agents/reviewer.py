"""Reviewer agent: evaluates initial and revised reports against retrieved sources."""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Callable, Literal

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from app.agents import (
    AgentExecutionError,
    TransientLLMError,
    create_gemini_llm,
    extract_text_content,
    format_sources_for_prompt,
    invoke_llm_with_retry,
    sanitize_agent_error,
)
from app.config import Settings
from app.graph.state import AgentState
from app.tools.validation import (
    CITATION_DISCLAIMER,
    CitationValidationResult,
    analyze_report_citations,
)

logger = logging.getLogger(__name__)

MIN_APPROVAL_SCORE = 7

REVIEWER_DISCLAIMER = (
    "Note: This automated LLM review evaluates consistency between the draft report "
    "and the retrieved search snippets; it does not independently verify or prove factual accuracy."
)

REVIEWER_SYSTEM_PROMPT = """You are the Reviewer agent in ResearchFlow AI.
Evaluate the generated research report strictly against the retrieved sources and the deterministic citation check summary.

Evaluate these criteria:
1. Factual consistency (do claims match the retrieved snippets?)
2. Citation coverage (are source URLs placed near relevant findings and listed in References?)
3. Relevance (does the report address the user's research topic?)
4. Completeness (does it include Executive Summary, Introduction, Key Findings, Detailed Analysis, Challenges and Limitations, Conclusion, References, and note insufficient evidence where applicable?)
5. Clarity and readability (is the writing well-structured and clear?)
6. Unsupported claims (are there any statistics, facts, or references not backed by the retrieved sources?)

Respond ONLY with a valid JSON object matching this exact schema:
{
  "score": <integer from 0 to 10>,
  "factual_consistency": "<brief evaluation>",
  "citation_coverage": "<brief evaluation>",
  "relevance": "<brief evaluation>",
  "completeness": "<brief evaluation>",
  "clarity": "<brief evaluation>",
  "unsupported_claims": "<list or note none found>",
  "has_significant_unsupported_claims": <true or false>,
  "strengths": ["<strength 1>", "..."],
  "weaknesses": ["<weakness 1>", "..."],
  "suggested_improvements": ["<improvement 1>", "..."],
  "decision": "APPROVED" or "NEEDS_REVISION",
  "revision_feedback": "<concise, actionable guidance for the Writer if revision is needed, or brief approval summary>"
}

Rules:
- Score must be an integer from 0 to 10.
- A high score alone must NOT automatically grant approval.
- Use "APPROVED" ONLY when the report is well-grounded in retrieved sources, includes all required sections, cites retrieved URLs properly, and has no significant unsupported claims (and score >= 7).
- Use "NEEDS_REVISION" if sources are empty, key sections or citations are missing, unretrieved URLs appear, or significant unsupported claims exist.
- Never claim that your review or URL checks independently prove factual accuracy.
"""


class ReviewEvaluation(BaseModel):
    """Structured review output validated via Pydantic."""

    score: int | float = Field(ge=0, le=10)
    factual_consistency: str = Field(default="Not evaluated")
    citation_coverage: str = Field(default="Not evaluated")
    relevance: str = Field(default="Not evaluated")
    completeness: str = Field(default="Not evaluated")
    clarity: str = Field(default="Not evaluated")
    unsupported_claims: str = Field(default="None identified")
    has_significant_unsupported_claims: bool = Field(default=False)
    strengths: list[str] = Field(default_factory=list)
    weaknesses: list[str] = Field(default_factory=list)
    suggested_improvements: list[str] = Field(default_factory=list)
    decision: Literal["APPROVED", "NEEDS_REVISION"]
    revision_feedback: str = Field(default="")

    @model_validator(mode="before")
    @classmethod
    def _normalize_legacy_and_nested_fields(cls, data: Any) -> Any:
        """Accept both Phase 2 flat schema and Phase 1 nested criteria_summary/status."""
        if not isinstance(data, dict):
            return data

        normalized = dict(data)
        if "decision" not in normalized and "status" in normalized:
            normalized["decision"] = normalized.pop("status")

        criteria = normalized.get("criteria_summary")
        if isinstance(criteria, dict):
            for key in (
                "factual_consistency",
                "citation_coverage",
                "relevance",
                "completeness",
                "clarity",
                "unsupported_claims",
            ):
                if key not in normalized and key in criteria:
                    normalized[key] = criteria[key]

        return normalized

    @field_validator(
        "factual_consistency",
        "citation_coverage",
        "relevance",
        "completeness",
        "clarity",
        "unsupported_claims",
        "revision_feedback",
        mode="before",
    )
    @classmethod
    def _coerce_list_to_str(cls, value: Any) -> Any:
        if isinstance(value, list):
            return "; ".join(str(item) for item in value) if value else "None identified"
        if value is None:
            return ""
        return str(value)

    @field_validator("score", mode="before")
    @classmethod
    def _normalize_score(cls, value: Any) -> Any:
        if isinstance(value, float) and value.is_integer():
            return int(value)
        return value


def _strip_json_fences(raw_text: str) -> str:
    """Extract JSON content if wrapped in Markdown code fences."""
    stripped = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", stripped, flags=re.DOTALL)
    if fence_match:
        return fence_match.group(1).strip()

    first_brace = stripped.find("{")
    last_brace = stripped.rfind("}")
    if first_brace != -1 and last_brace > first_brace:
        return stripped[first_brace : last_brace + 1]
    return stripped


def _parse_review_response(raw_text: str) -> ReviewEvaluation:
    """Parse raw model output into a validated ReviewEvaluation."""
    cleaned_json = _strip_json_fences(raw_text)
    try:
        # strict=False tolerates literal newlines inside LLM-emitted JSON strings.
        payload = json.loads(cleaned_json, strict=False)
        return ReviewEvaluation.model_validate(payload)
    except (json.JSONDecodeError, ValidationError) as exc:
        raise AgentExecutionError(
            "Reviewer returned output that could not be parsed as valid review JSON."
        ) from exc


def _synthesize_revision_feedback(evaluation: ReviewEvaluation) -> str:
    """Build actionable feedback if the model omitted explicit revision_feedback."""
    if evaluation.revision_feedback.strip():
        return evaluation.revision_feedback.strip()

    parts: list[str] = []
    if evaluation.weaknesses:
        parts.append("Weaknesses to address: " + "; ".join(evaluation.weaknesses))
    if evaluation.suggested_improvements:
        parts.append("Suggested improvements: " + "; ".join(evaluation.suggested_improvements))
    if not parts:
        parts.append("Address unsupported claims, missing sections, or citation gaps.")
    return " ".join(parts)


def _apply_approval_rules(
    evaluation: ReviewEvaluation,
    sources: list[dict[str, Any]],
    citation_result: CitationValidationResult,
) -> ReviewEvaluation:
    """Enforce deterministic quality criteria so high scores alone never bypass grounding."""
    blockers: list[str] = []

    if not sources:
        blockers.append("No retrieved web sources are available to support claims.")
    if evaluation.score < MIN_APPROVAL_SCORE:
        blockers.append(f"Review score ({evaluation.score}/10) is below the {MIN_APPROVAL_SCORE}/10 approval threshold.")
    if evaluation.has_significant_unsupported_claims:
        blockers.append("Significant unsupported claims were identified in the report.")
    if citation_result.unmatched_report_urls:
        blockers.append(
            "Report includes URLs not present in retrieved sources: "
            + ", ".join(citation_result.unmatched_report_urls)
        )
    if citation_result.source_validation.valid_urls and not citation_result.cited_source_urls:
        blockers.append("Report does not cite any of the valid retrieved source URLs.")

    if not blockers:
        feedback = evaluation.revision_feedback.strip() or "Report meets approval criteria."
        return evaluation.model_copy(update={"revision_feedback": feedback})

    weaknesses = list(evaluation.weaknesses)
    improvements = list(evaluation.suggested_improvements)
    for blocker in blockers:
        if blocker not in weaknesses:
            weaknesses.append(blocker)

    if citation_result.uncited_source_urls:
        improvements.append(
            "Consider citing remaining retrieved sources where relevant: "
            + ", ".join(citation_result.uncited_source_urls)
        )

    combined_feedback = _synthesize_revision_feedback(evaluation)
    blocker_summary = " ".join(blockers)
    if blocker_summary not in combined_feedback:
        combined_feedback = f"{combined_feedback} Required fixes: {blocker_summary}".strip()

    return evaluation.model_copy(
        update={
            "decision": "NEEDS_REVISION",
            "weaknesses": weaknesses,
            "suggested_improvements": improvements,
            "revision_feedback": combined_feedback,
        }
    )


def _format_citation_summary_for_prompt(citation_result: CitationValidationResult) -> str:
    """Summarize deterministic URL and citation checks for the Reviewer LLM prompt."""
    src_val = citation_result.source_validation
    return (
        f"- Total retrieved sources: {src_val.total_sources}\n"
        f"- Valid source URLs: {len(src_val.valid_urls)}\n"
        f"- Empty source URL indices: {src_val.empty_url_indices or 'None'}\n"
        f"- Malformed source URLs: {src_val.malformed_urls or 'None'}\n"
        f"- References section present: {citation_result.has_references_section}\n"
        f"- Retrieved sources cited in report: {len(citation_result.cited_source_urls)}/{len(src_val.valid_urls)} "
        f"({citation_result.citation_coverage_percent}%)\n"
        f"- Uncited retrieved URLs: {citation_result.uncited_source_urls or 'None'}\n"
        f"- Unmatched URLs in report (not in retrieved sources): {citation_result.unmatched_report_urls or 'None'}"
    )


def _format_review_text(
    evaluation: ReviewEvaluation,
    citation_result: CitationValidationResult,
) -> str:
    """Format a ReviewEvaluation and citation metrics into a readable report section."""
    if isinstance(evaluation.score, float) and evaluation.score.is_integer():
        score_display = f"{int(evaluation.score)}/10"
    elif isinstance(evaluation.score, float):
        score_display = f"{evaluation.score:.1f}/10"
    else:
        score_display = f"{evaluation.score}/10"

    def _bullets(items: list[str], empty_label: str) -> str:
        if not items:
            return f"- {empty_label}"
        return "\n".join(f"- {item}" for item in items)

    src_val = citation_result.source_validation
    return (
        f"Approval Status: {evaluation.decision}\n"
        f"Review Score: {score_display}\n\n"
        "Evaluation Criteria:\n"
        f"- Factual Consistency: {evaluation.factual_consistency}\n"
        f"- Citation Coverage: {evaluation.citation_coverage}\n"
        f"- Relevance: {evaluation.relevance}\n"
        f"- Completeness: {evaluation.completeness}\n"
        f"- Clarity: {evaluation.clarity}\n"
        f"- Unsupported Claims: {evaluation.unsupported_claims}\n\n"
        "Deterministic Source & Citation Check:\n"
        f"- Valid Source URLs: {len(src_val.valid_urls)}/{src_val.total_sources}\n"
        f"- Malformed/Empty URLs: {len(src_val.malformed_urls)} malformed, {len(src_val.empty_url_indices)} empty\n"
        f"- Report Citation Coverage: {len(citation_result.cited_source_urls)}/{len(src_val.valid_urls)} "
        f"({citation_result.citation_coverage_percent}%)\n"
        f"- Unmatched Report URLs: {len(citation_result.unmatched_report_urls)}\n"
        f"- References Section Present: {citation_result.has_references_section}\n\n"
        "Strengths:\n"
        f"{_bullets(evaluation.strengths, 'None noted.')}\n\n"
        "Weaknesses:\n"
        f"{_bullets(evaluation.weaknesses, 'None noted.')}\n\n"
        "Suggested Improvements:\n"
        f"{_bullets(evaluation.suggested_improvements, 'None noted.')}\n\n"
        f"Revision Feedback: {evaluation.revision_feedback or 'None.'}\n\n"
        "Verification Scope:\n"
        "1. URL syntax validation checks HTTP/HTTPS format and hostname only.\n"
        "2. Retrieved-source matching checks report URLs against Tavily search results.\n"
        "3. LLM-based review checks consistency between the report and retrieved snippets.\n"
        "4. Independent webpage fetching and primary-source verification are not implemented.\n\n"
        f"{REVIEWER_DISCLAIMER}\n"
        f"{CITATION_DISCLAIMER}"
    )


def _format_review_failure_text(
    error_message: str,
    citation_result: CitationValidationResult,
) -> str:
    """Format a clear REVIEW_FAILED notice while preserving deterministic citation checks."""
    src_val = citation_result.source_validation
    return (
        "Review Status: REVIEW_FAILED\n"
        "Approval Status: NOT APPROVED (Automated LLM review unavailable)\n\n"
        f"Failure Reason: {error_message}\n\n"
        "Deterministic Source & Citation Check:\n"
        f"- Valid Source URLs: {len(src_val.valid_urls)}/{src_val.total_sources}\n"
        f"- Malformed/Empty URLs: {len(src_val.malformed_urls)} malformed, {len(src_val.empty_url_indices)} empty\n"
        f"- Report Citation Coverage: {len(citation_result.cited_source_urls)}/{len(src_val.valid_urls)} "
        f"({citation_result.citation_coverage_percent}%)\n"
        f"- Unmatched Report URLs: {len(citation_result.unmatched_report_urls)}\n"
        f"- References Section Present: {citation_result.has_references_section}\n\n"
        "Note: The Writer agent's generated report has been preserved, but automated "
        "LLM review could not complete after transient retries. Treat this draft as unreviewed.\n"
        f"{CITATION_DISCLAIMER}"
    )


def run_reviewer(
    state: AgentState,
    settings: Settings,
    *,
    llm: Any | None = None,
    sleep_fn: Callable[[float], None] | None = None,
) -> dict[str, Any]:
    """Evaluate the draft or revised report and record review history."""
    topic = state.get("topic", "").strip()
    sources = state.get("sources") or []
    report = state.get("report", "").strip()
    current_revision = int(state.get("revision_count") or 0)
    existing_history = list(state.get("review_history") or [])

    if not report:
        raise AgentExecutionError("Cannot review an empty report.")

    if current_revision == 0:
        logger.info("[REVIEWER] Reviewing report")
    else:
        logger.info("[REVIEWER] Reviewing revised report (revision #%d)", current_revision)

    citation_result = analyze_report_citations(report, sources)
    evidence_text = format_sources_for_prompt(sources)
    citation_summary = _format_citation_summary_for_prompt(citation_result)

    human_prompt = (
        f"Research Topic: {topic}\n"
        f"Revision Attempt: {current_revision}\n\n"
        f"Retrieved Sources:\n{evidence_text}\n\n"
        f"Deterministic Source & Citation Check:\n{citation_summary}\n\n"
        f"Generated Report:\n{report}\n\n"
        "Return your JSON review evaluation."
    )

    try:
        model = llm or create_gemini_llm(settings, json_mode=True)
    except Exception as exc:
        raise sanitize_agent_error(exc, settings, "Reviewer") from exc

    retry_kwargs = {"sleep_fn": sleep_fn} if sleep_fn is not None else {}
    try:
        response = invoke_llm_with_retry(
            model,
            [
                SystemMessage(content=REVIEWER_SYSTEM_PROMPT),
                HumanMessage(content=human_prompt),
            ],
            settings,
            "Reviewer",
            **retry_kwargs,
        )
    except TransientLLMError as exc:
        safe_error = str(exc)
        logger.error("[REVIEWER] Exhausted transient retries: %s", safe_error)
        failure_entry = {
            "revision_number": current_revision,
            "score": 0,
            "decision": "REVIEW_FAILED",
            "factual_consistency": "Review failed due to transient Gemini API unavailability.",
            "citation_coverage": f"Deterministic URL coverage: {citation_result.citation_coverage_percent}%",
            "relevance": "Not evaluated (LLM review unavailable).",
            "completeness": "Not evaluated (LLM review unavailable).",
            "clarity": "Not evaluated (LLM review unavailable).",
            "unsupported_claims": "Not evaluated (LLM review unavailable).",
            "strengths": [],
            "weaknesses": [safe_error],
            "suggested_improvements": ["Re-run review when the Gemini API service stabilizes."],
            "revision_feedback": safe_error,
            "citation_coverage_percent": citation_result.citation_coverage_percent,
        }
        return {
            "review": _format_review_failure_text(safe_error, citation_result),
            "approved": False,
            "revision_feedback": "",
            "final_status": "REVIEW_FAILED",
            "review_status": "REVIEW_FAILED",
            "review_history": existing_history + [failure_entry],
            "source_validation": citation_result.model_dump(),
        }

    raw_text = extract_text_content(getattr(response, "content", response))
    if not raw_text:
        raise AgentExecutionError("Reviewer received an empty response from the language model.")

    parsed = _parse_review_response(raw_text)
    evaluation = _apply_approval_rules(parsed, sources, citation_result)
    is_approved = evaluation.decision == "APPROVED"

    logger.info("[REVIEWER] Decision: %s (score=%s/10)", evaluation.decision, evaluation.score)

    history_entry = {
        "revision_number": current_revision,
        "score": evaluation.score,
        "decision": evaluation.decision,
        "factual_consistency": evaluation.factual_consistency,
        "citation_coverage": evaluation.citation_coverage,
        "relevance": evaluation.relevance,
        "completeness": evaluation.completeness,
        "clarity": evaluation.clarity,
        "unsupported_claims": evaluation.unsupported_claims,
        "strengths": evaluation.strengths,
        "weaknesses": evaluation.weaknesses,
        "suggested_improvements": evaluation.suggested_improvements,
        "revision_feedback": evaluation.revision_feedback,
        "citation_coverage_percent": citation_result.citation_coverage_percent,
    }

    return {
        "review": _format_review_text(evaluation, citation_result),
        "approved": is_approved,
        "revision_feedback": "" if is_approved else evaluation.revision_feedback,
        "final_status": evaluation.decision,
        "review_status": evaluation.decision,
        "review_history": existing_history + [history_entry],
        "source_validation": citation_result.model_dump(),
    }


def create_reviewer_node(
    settings: Settings,
    *,
    llm: Any | None = None,
) -> Callable[[AgentState], dict[str, Any]]:
    """Build a LangGraph node callable for the Reviewer agent."""

    def reviewer_node(state: AgentState) -> dict[str, Any]:
        return run_reviewer(state, settings, llm=llm)

    return reviewer_node
