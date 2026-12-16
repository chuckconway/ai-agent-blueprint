"""Steps shared by the integration tests."""

from uuid import UUID, uuid4

from app.core.database.unit_of_work import AsyncUnitOfWork
from app.core.models.user import User


async def create_user() -> UUID:
    """Store a user and return their ID."""
    async with AsyncUnitOfWork() as uow:
        user = User(email=f"{uuid4()}@example.com", display_name="Test")
        uow.session.add(user)
        await uow.flush()
        return user.id
