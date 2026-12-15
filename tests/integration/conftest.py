"""Fixtures for tests that use a real database."""

from collections.abc import AsyncIterator

import pytest

from app.core.database import engine


@pytest.fixture(autouse=True)
async def fresh_engine() -> AsyncIterator[None]:
    """Give each test its own engine, because connections belong to one event loop."""
    yield
    await engine.get_engine().dispose()
    engine._engine = engine._session_factory = None
