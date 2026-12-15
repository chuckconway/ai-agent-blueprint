"""Refuses to start the API with settings that would let anyone in."""

from app.api.auth.factory import get_auth_provider
from app.core.config import Settings

MIN_SECRET_BYTES = 32  # RFC 7518 requires this much for HS256


def refuse_unsafe_settings(settings: Settings) -> None:
    """Raise RuntimeError if the login settings can't work, or aren't safe outside development."""
    problems = []
    try:
        get_auth_provider(settings)
    except ValueError as exc:
        problems.append(str(exc))
    if settings.environment == "production":
        if settings.auth_provider == "dev":
            problems.append("AUTH_PROVIDER=dev has a published password. Add a real one in app/api/auth/factory.py")
        if len(settings.jwt_secret_key.encode()) < MIN_SECRET_BYTES:
            problems.append("JWT_SECRET_KEY is too short, so logins could be forged. Run: openssl rand -hex 32")
        if problems:
            problems.append("If this is your own machine, set ENVIRONMENT=development in .env instead")
    if problems:
        raise RuntimeError("\n- ".join(["Refusing to start:", *problems]))
