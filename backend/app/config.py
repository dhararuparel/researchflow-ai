"""Configuration management and environment validation for ResearchFlow AI."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable

from dotenv import load_dotenv
from pydantic import BaseModel, Field

DEFAULT_LLM_MODEL = "gemini-2.5-flash"


class ConfigError(ValueError):
    """Raised when required application configuration is missing or invalid."""


class Settings(BaseModel):
    """Validated runtime settings loaded from environment variables."""

    google_api_key: str = Field(..., repr=False)
    tavily_api_key: str = Field(..., repr=False)
    llm_model: str = Field(default=DEFAULT_LLM_MODEL)


def load_settings(
    env_file: str | Path | None = None,
    *,
    load_env: bool = True,
) -> Settings:
    """Load and validate required environment configuration.

    Args:
        env_file: Optional path to a `.env` file. If omitted and `load_env` is True,
            python-dotenv searches standard locations starting from the current directory.
        load_env: Whether to call `load_dotenv` before reading `os.environ`.

    Returns:
        A validated `Settings` instance.

    Raises:
        ConfigError: If any required API keys are missing or empty.
    """
    if load_env:
        if env_file is not None:
            load_dotenv(dotenv_path=env_file, override=False)
        else:
            default_env = Path(__file__).resolve().parents[1] / ".env"
            if default_env.exists():
                load_dotenv(dotenv_path=default_env, override=False)
            else:
                load_dotenv(override=False)

    google_api_key = os.getenv("GOOGLE_API_KEY", "").strip()
    tavily_api_key = os.getenv("TAVILY_API_KEY", "").strip()
    llm_model = os.getenv("LLM_MODEL", DEFAULT_LLM_MODEL).strip() or DEFAULT_LLM_MODEL

    missing: list[str] = []
    if not google_api_key:
        missing.append("GOOGLE_API_KEY")
    if not tavily_api_key:
        missing.append("TAVILY_API_KEY")

    if missing:
        missing_list = ", ".join(missing)
        raise ConfigError(
            f"Missing required environment variable(s): {missing_list}. "
            "Set them in backend/.env (see backend/.env.example)."
        )

    return Settings(
        google_api_key=google_api_key,
        tavily_api_key=tavily_api_key,
        llm_model=llm_model,
    )


def redact_secrets(text: str, secrets: Iterable[str] = ()) -> str:
    """Remove known secret values from text before displaying errors to users."""
    sanitized = text
    for secret in secrets:
        if secret and len(secret) >= 4:
            sanitized = sanitized.replace(secret, "[REDACTED]")
    return sanitized
