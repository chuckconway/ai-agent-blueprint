"""The authenticated user, as passed between layers."""

from dataclasses import dataclass


@dataclass(frozen=True)
class UserContext:
    """Carries authenticated user info through the request lifecycle."""

    user_id: str
    email: str
    display_name: str
