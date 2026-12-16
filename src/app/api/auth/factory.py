"""Factory for selecting the appropriate auth provider based on configuration."""

from app.api.auth.dev_provider import DevAuthProvider
from app.api.auth.protocol import AuthProvider
from app.core.config import Settings


def get_auth_provider(settings: Settings) -> AuthProvider:
    """Return the auth provider instance matching the configured auth_provider setting.

    Only the development login is included. Add your own here: a class with the
    `authenticate` method from `AuthProvider`, and a branch for its name. A login that
    redirects, such as Google, also needs its own routes in `app/api/routes/auth.py`.

    Raises ValueError if the configured provider is unknown.
    """
    if settings.auth_provider == "dev":
        return DevAuthProvider()
    raise ValueError(f"Unknown auth provider: {settings.auth_provider}")
