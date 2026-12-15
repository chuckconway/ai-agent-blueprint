"""Agno SDK adapter factory."""

from typing import TYPE_CHECKING

from app.core.config import Settings

if TYPE_CHECKING:
    from .adapter import AgnoAdapter


def create_adapter(settings: Settings) -> "AgnoAdapter":
    """Create an AgnoAdapter configured from application settings."""
    from .adapter import AgnoAdapter

    return AgnoAdapter(settings)
