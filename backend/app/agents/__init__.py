"""Shared agent utilities, retry handling, and exceptions for ResearchFlow AI."""

from __future__ import annotations

import logging
import random
import re
import time
from typing import Any, Callable

from langchain_google_genai import ChatGoogleGenerativeAI

from app.config import Settings, redact_secrets

logger = logging.getLogger(__name__)

DEFAULT_LLM_MAX_ATTEMPTS = 3
DEFAULT_RETRY_BASE_DELAY_SECONDS = 1.0
DEFAULT_RETRY_BACKOFF_FACTOR = 2.0
DEFAULT_RETRY_MAX_DELAY_SECONDS = 15.0
DEFAULT_MAX_TOTAL_RETRY_SECONDS = 30.0
DEFAULT_JITTER_RATIO = 0.25

_TRANSIENT_STATUS_CODES = {429, 503}
_PERMANENT_STATUS_CODES = {400, 401, 403, 404, 422}

_PERMANENT_ERROR_MARKERS = (
    "api_key_invalid",
    "api key not valid",
    "invalid api key",
    "permission_denied",
    "permission denied",
    "unauthenticated",
    "unauthorized",
    "invalid_argument",
    "invalid argument",
    "malformed",
    "bad request",
)

_TRANSIENT_ERROR_MARKERS = (
    "503",
    "429",
    "service unavailable",
    "unavailable",
    "high demand",
    "overloaded",
    "resource_exhausted",
    "resource exhausted",
    "too many requests",
    "rate limit",
)

_RETRY_AFTER_TEXT_RE = re.compile(
    r"retry[-_\s]?after[:=\s]+(\d+(?:\.\d+)?)\s*s?",
    re.IGNORECASE,
)


class AgentExecutionError(RuntimeError):
    """Raised when an LLM-backed agent fails during execution."""


class TransientLLMError(AgentExecutionError):
    """Raised when an LLM call fails after exhausting transient 503/429 retries."""


def create_gemini_llm(
    settings: Settings,
    *,
    temperature: float | None = None,
    json_mode: bool = False,
) -> ChatGoogleGenerativeAI:
    """Create a configured Gemini chat model instance (SDK retries disabled for explicit control)."""
    kwargs: dict[str, Any] = {
        "model": settings.llm_model,
        "google_api_key": settings.google_api_key,
        # 1 attempt inside the SDK so our backoff helper controls 503/429 retries.
        "max_retries": 1,
    }
    if temperature is not None:
        kwargs["temperature"] = temperature
    if json_mode:
        kwargs["response_mime_type"] = "application/json"
    return ChatGoogleGenerativeAI(**kwargs)


def _iter_exception_chain(exc: BaseException) -> list[BaseException]:
    chain: list[BaseException] = []
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        chain.append(current)
        current = current.__cause__ or current.__context__
    return chain


def is_transient_gemini_error(exc: BaseException) -> bool:
    """Return True only for transient 503/429 Gemini errors, never permanent errors."""
    for err in _iter_exception_chain(exc):
        for attr in ("code", "status_code"):
            raw_code = getattr(err, attr, None)
            if isinstance(raw_code, int):
                if raw_code in _PERMANENT_STATUS_CODES:
                    return False
                if raw_code in _TRANSIENT_STATUS_CODES:
                    return True

        lowered = str(err).lower()
        if any(marker in lowered for marker in _PERMANENT_ERROR_MARKERS):
            return False
        if any(marker in lowered for marker in _TRANSIENT_ERROR_MARKERS):
            return True

    return False


def extract_retry_after_seconds(exc: BaseException) -> float | None:
    """Extract numeric Retry-After seconds from HTTP headers, attributes, or text."""
    for err in _iter_exception_chain(exc):
        direct = getattr(err, "retry_after", None)
        if isinstance(direct, (int, float)) and direct >= 0:
            return float(direct)

        headers = getattr(err, "headers", None)
        if headers is None and getattr(err, "response", None) is not None:
            headers = getattr(err.response, "headers", None)

        if isinstance(headers, dict):
            for key, val in headers.items():
                if str(key).lower() == "retry-after":
                    try:
                        parsed = float(str(val).strip())
                        if parsed >= 0:
                            return parsed
                    except ValueError:
                        pass

        match = _RETRY_AFTER_TEXT_RE.search(str(err))
        if match:
            try:
                parsed = float(match.group(1))
                if parsed >= 0:
                    return parsed
            except ValueError:
                pass

    return None


def invoke_llm_with_retry(
    model: Any,
    messages: Any,
    settings: Settings,
    agent_name: str,
    *,
    max_attempts: int = DEFAULT_LLM_MAX_ATTEMPTS,
    base_delay: float = DEFAULT_RETRY_BASE_DELAY_SECONDS,
    backoff_factor: float = DEFAULT_RETRY_BACKOFF_FACTOR,
    max_delay: float = DEFAULT_RETRY_MAX_DELAY_SECONDS,
    max_total_retry_seconds: float = DEFAULT_MAX_TOTAL_RETRY_SECONDS,
    jitter_fn: Callable[[float], float] | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    monotonic_fn: Callable[[], float] = time.monotonic,
) -> Any:
    """Invoke an LLM with bounded exponential backoff, jitter, and Retry-After support."""
    attempts = max(1, int(max_attempts))
    start_time = monotonic_fn()
    effective_jitter = jitter_fn or (
        lambda delay: delay * random.uniform(0.0, DEFAULT_JITTER_RATIO)
    )

    for attempt in range(1, attempts + 1):
        try:
            return model.invoke(messages)
        except Exception as exc:
            transient = is_transient_gemini_error(exc)
            if not transient:
                raise sanitize_agent_error(exc, settings, agent_name) from exc

            elapsed = max(0.0, monotonic_fn() - start_time)
            remaining_budget = max_total_retry_seconds - elapsed

            if attempt >= attempts or remaining_budget <= 0:
                safe_detail = redact_secrets(
                    str(exc),
                    secrets=settings.secret_values(),
                )
                raise TransientLLMError(
                    f"{agent_name} failed after {attempt} attempt(s) due to transient Gemini API "
                    f"unavailability/rate limiting: {safe_detail or exc.__class__.__name__}"
                ) from exc

            exp_delay = min(max_delay, base_delay * (backoff_factor ** (attempt - 1)))
            retry_after = extract_retry_after_seconds(exc)
            if retry_after is not None:
                delay = min(max_delay, max(exp_delay, retry_after))
            else:
                delay = min(max_delay, exp_delay + max(0.0, effective_jitter(exp_delay)))

            delay = min(delay, remaining_budget)
            if delay <= 0:
                safe_detail = redact_secrets(
                    str(exc),
                    secrets=settings.secret_values(),
                )
                raise TransientLLMError(
                    f"{agent_name} retry time budget exhausted after {attempt} attempt(s): "
                    f"{safe_detail or exc.__class__.__name__}"
                ) from exc

            logger.warning(
                "[%s] Transient Gemini API error on attempt %d/%d; retrying in %.2fs",
                agent_name.upper(),
                attempt,
                attempts,
                delay,
            )
            sleep_fn(delay)

    raise AgentExecutionError(f"{agent_name} failed unexpectedly without returning a response.")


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
        secrets=settings.secret_values(),
    )
    if not safe_detail:
        safe_detail = exc.__class__.__name__
    return AgentExecutionError(f"{agent_name} failed: {safe_detail}")
