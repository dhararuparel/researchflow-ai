"""Shared agent utilities and exceptions for ResearchFlow AI."""

from __future__ import annotations

from typing import Any

from langchain_google_genai import ChatGoogleGenerativeAI

from app.config import Settings, redact_secrets


class AgentExecutionError(RuntimeError):
    """Raised when an LLM-backed agent fails during execution."""


def create_gemini_llm(
    settings: Settings,
    *,
    temperature: float | None = None,
    json_mode: bool = False,
) -> ChatGoogleGenerativeAI:
    """Create a configured Gemini chat model instance."""
    kwargs: dict[str, Any] = {
        "model": settings.llm_model,
        "google_api_key": settings.google_api_key,
        "max_retries": 4,
    }
    if temperature is not None:
        kwargs["temperature"] = temperature
    if json_mode:
        kwargs["response_mime_type"] = "application/json"
    return ChatGoogleGenerativeAI(**kwargs)


def extract_text_content(content: Any) -> str:
    """Normalize LangChain message content (string or content-block list) to plain text."""
    if isinstance(content, str):
        return content.strip()

    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and "text" in block:
                parts.append(str(block["text"]))
        return "\n".join(part for part in parts if part).strip()

    return str(content or "").strip()


def format_sources_for_prompt(sources: list[dict[str, Any]]) -> str:
    """Format retrieved source dictionaries into an indexed evidence block for prompts."""
    if not sources:
        return "No sources retrieved."

    formatted: list[str] = []
    for index, source in enumerate(sources, start=1):
        title = str(source.get("title") or "Untitled Source").strip()
        url = str(source.get("url") or "N/A").strip()
        score = source.get("score", 0.0)
        content = str(source.get("content") or "No content snippet available.").strip()
        formatted.append(
            f"[{index}] Title: {title}\n"
            f"URL: {url}\n"
            f"Relevance Score: {score}\n"
            f"Evidence Snippet: {content}"
        )

    return "\n\n".join(formatted)


def sanitize_agent_error(exc: Exception, settings: Settings, agent_name: str) -> AgentExecutionError:
    """Wrap an unexpected agent exception without leaking API keys."""
    safe_detail = redact_secrets(
        str(exc),
        secrets=(settings.google_api_key, settings.tavily_api_key),
    )
    if not safe_detail:
        safe_detail = exc.__class__.__name__
    return AgentExecutionError(f"{agent_name} failed: {safe_detail}")
