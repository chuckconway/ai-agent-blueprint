"""The authenticated user, as passed between layers."""

from dataclasses import dataclass
from typing import NewType
from uuid import UUID

# The authenticated user's ID. A tool parameter of this type is filled in by the app, never by the model.
UserId = NewType("UserId", UUID)


@dataclass(frozen=True)
class UserContext:
    """Carries authenticated user info through the request lifecycle."""

    user_id: str
    email: str
    display_name: str
