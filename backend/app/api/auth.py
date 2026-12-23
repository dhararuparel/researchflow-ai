"""Supabase JWT verification and FastAPI authentication dependencies."""

from __future__ import annotations

from dataclasses import dataclass
import threading
from typing import Any, Callable
from uuid import UUID

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import jwt
from jwt import InvalidTokenError, PyJWKClient

from app.config import ConfigError, Settings

_bearer_scheme = HTTPBearer(auto_error=False)


class AuthConfigurationError(RuntimeError):
    """Raised when server-side JWT verification settings are missing."""


class TokenVerificationError(ValueError):
    """Raised when a bearer token is missing, malformed, expired, or invalid."""


@dataclass(frozen=True)
class AuthenticatedUser:
    """Verified user identity extracted from a signed Supabase JWT."""

    user_id: str
    email: str | None
    access_token: str


class SupabaseJWTVerifier:
    """Verifies Supabase access tokens via JWKS (ES256/RS256) or HS256 secret."""

    def __init__(self, settings_loader: Callable[[], Settings]) -> None:
        self._settings_loader = settings_loader
        self._lock = threading.Lock()
        self._jwk_clients: dict[str, PyJWKClient] = {}

    def _get_jwk_client(self, jwks_url: str) -> PyJWKClient:
        with self._lock:
            client = self._jwk_clients.get(jwks_url)
            if client is None:
                client = PyJWKClient(jwks_url, cache_keys=True, lifespan=300)
                self._jwk_clients[jwks_url] = client
            return client

    def verify_token(self, token: str) -> AuthenticatedUser:
        """Verify JWT signature, expiry, issuer, audience, and UUID subject."""
        cleaned_token = token.strip()
        if not cleaned_token:
            raise TokenVerificationError("Authorization token is empty.")

        try:
            settings = self._settings_loader()
        except ConfigError as exc:
            raise AuthConfigurationError(str(exc)) from exc

        if not settings.auth_configured:
            raise AuthConfigurationError(
                "Authentication is not configured. Set SUPABASE_URL or SUPABASE_JWT_SECRET."
            )

        try:
            header = jwt.get_unverified_header(cleaned_token)
        except InvalidTokenError as exc:
            raise TokenVerificationError("Invalid authorization token header.") from exc

        alg = str(header.get("alg") or "").upper()
        if not alg or alg == "NONE":
            raise TokenVerificationError("Unsupported token signing algorithm.")

        issuer = f"{settings.supabase_url}/auth/v1" if settings.supabase_url else None
        decode_options = {
            "require": ["exp", "sub"],
            "verify_exp": True,
            "verify_aud": bool(settings.supabase_jwt_audience),
            "verify_iss": bool(issuer),
        }

        try:
            if alg == "HS256":
                if not settings.supabase_jwt_secret:
                    raise TokenVerificationError(
                        "HS256 token rejected because SUPABASE_JWT_SECRET is not configured."
                    )
                payload: dict[str, Any] = jwt.decode(
                    cleaned_token,
                    settings.supabase_jwt_secret,
                    algorithms=["HS256"],
                    audience=settings.supabase_jwt_audience,
                    issuer=issuer,
                    options=decode_options,
                )
            elif alg in {"ES256", "RS256"}:
                jwks_url = settings.supabase_jwks_url or (
                    f"{settings.supabase_url}/auth/v1/.well-known/jwks.json"
                    if settings.supabase_url
                    else ""
                )
                if not jwks_url:
                    raise TokenVerificationError("JWKS endpoint is not configured.")
                jwk_client = self._get_jwk_client(jwks_url)
                signing_key = jwk_client.get_signing_key_from_jwt(cleaned_token)
                payload = jwt.decode(
                    cleaned_token,
                    signing_key.key,
                    algorithms=[alg],
                    audience=settings.supabase_jwt_audience,
                    issuer=issuer,
                    options=decode_options,
                )
            else:
                raise TokenVerificationError(f"Unsupported token algorithm '{alg}'.")
        except TokenVerificationError:
            raise
        except InvalidTokenError as exc:
            raise TokenVerificationError("Invalid or expired authentication token.") from exc
        except Exception as exc:
            raise TokenVerificationError("Unable to verify authentication token.") from exc

        raw_sub = str(payload.get("sub") or "").strip()
        try:
            normalized_uid = str(UUID(raw_sub))
        except ValueError as exc:
            raise TokenVerificationError("Token subject is not a valid user UUID.") from exc

        email = payload.get("email")
        return AuthenticatedUser(
            user_id=normalized_uid,
            email=str(email) if email else None,
            access_token=cleaned_token,
        )


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
) -> AuthenticatedUser:
    """FastAPI dependency that authenticates requests from a verified Bearer JWT."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid Bearer authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    verifier: SupabaseJWTVerifier = request.app.state.token_verifier
    try:
        return verifier.verify_token(credentials.credentials)
    except AuthConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except TokenVerificationError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
