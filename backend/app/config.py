"""Configuration management and environment validation for ResearchFlow AI."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable

from dotenv import load_dotenv
from pydantic import BaseModel, Field

DEFAULT_LLM_MODEL = "gemini-2.5-flash"
DEFAULT_JWT_AUDIENCE = "authenticated"
DEFAULT_MAX_CONCURRENT_JOBS = 3


class ConfigError(ValueError):
    """Raised when required application configuration is missing or invalid."""


class Settings(BaseModel):
    """Validated runtime settings loaded from environment variables."""

    google_api_key: str = Field(..., repr=False)
    tavily_api_key: str = Field(..., repr=False)
    llm_model: str = Field(default=DEFAULT_LLM_MODEL)

    # Supabase Auth & PostgreSQL persistence configuration (optional for CLI mode)
    supabase_url: str = Field(default="")
    supabase_anon_key: str = Field(default="", repr=False)
    supabase_service_role_key: str = Field(default="", repr=False)
    supabase_jwt_secret: str = Field(default="", repr=False)
    supabase_jwks_url: str = Field(default="")
    supabase_jwt_audience: str = Field(default=DEFAULT_JWT_AUDIENCE)
    database_url: str = Field(default="", repr=False)

    cors_origins: str = Field(default="http://localhost:3000,http://127.0.0.1:3000")
    max_concurrent_jobs: int = Field(default=DEFAULT_MAX_CONCURRENT_JOBS)

    @property
    def supabase_configured(self) -> bool:
        """Return True when Supabase URL and anon key are configured."""
        return bool(self.supabase_url and self.supabase_anon_key)

    @property
    def auth_configured(self) -> bool:
        """Return True when JWT signature verification is configured."""
        return bool(self.supabase_jwt_secret or self.supabase_jwks_url or self.supabase_url)

    def secret_values(self) -> tuple[str, ...]:
        """Return all configured secret strings for error redaction."""
        return tuple(
            s
            for s in (
                self.google_api_key,
                self.tavily_api_key,
                self.supabase_anon_key,
                self.supabase_service_role_key,
                self.supabase_jwt_secret,
                self.database_url,
            )
            if s
        )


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
        ConfigError: If required LLM/search API keys are missing or empty.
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

    supabase_url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    supabase_anon_key = os.getenv("SUPABASE_ANON_KEY", "").strip()
    supabase_service_role_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    supabase_jwt_secret = os.getenv("SUPABASE_JWT_SECRET", "").strip()
    supabase_jwks_url = os.getenv("SUPABASE_JWKS_URL", "").strip()
    supabase_jwt_audience = (
        os.getenv("SUPABASE_JWT_AUDIENCE", DEFAULT_JWT_AUDIENCE).strip()
        or DEFAULT_JWT_AUDIENCE
    )
    database_url = os.getenv("DATABASE_URL", "").strip()
    cors_origins = (
        os.getenv("CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000").strip()
        or "http://localhost:3000,http://127.0.0.1:3000"
    )
    raw_max_jobs = os.getenv("MAX_CONCURRENT_JOBS", str(DEFAULT_MAX_CONCURRENT_JOBS)).strip()
    try:
        max_concurrent_jobs = max(1, int(raw_max_jobs))
    except ValueError:
        max_concurrent_jobs = DEFAULT_MAX_CONCURRENT_JOBS

    return Settings(
        google_api_key=google_api_key,
        tavily_api_key=tavily_api_key,
        llm_model=llm_model,
        supabase_url=supabase_url,
        supabase_anon_key=supabase_anon_key,
        supabase_service_role_key=supabase_service_role_key,
        supabase_jwt_secret=supabase_jwt_secret,
        supabase_jwks_url=supabase_jwks_url,
        supabase_jwt_audience=supabase_jwt_audience,
        database_url=database_url,
        cors_origins=cors_origins,
        max_concurrent_jobs=max_concurrent_jobs,
    )


def redact_secrets(text: str, secrets: Iterable[str] = ()) -> str:
    """Remove known secret values from text before displaying errors to users."""
    sanitized = text
    for secret in secrets:
        if secret and len(secret) >= 4:
            sanitized = sanitized.replace(secret, "[REDACTED]")
    return sanitized
