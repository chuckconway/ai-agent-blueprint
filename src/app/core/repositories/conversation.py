"""Repository for the Conversation aggregate: conversations and their messages."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.models.conversation import Conversation, Message
from app.core.repositories.base import BaseRepository


class ConversationRepository(BaseRepository[Conversation]):
    """Data access for conversations. Reads are scoped to an owner, so callers can't forget the check."""

    model_class = Conversation

    async def get_owned(self, conversation_id: UUID, user_id: UUID, *, lock: bool = False) -> Conversation | None:
        """Retrieve a user's conversation, or None if it doesn't exist or isn't theirs.

        Args:
            conversation_id: The conversation to find.
            user_id: The user who must own it.
            lock: Hold a row lock until the transaction ends.
        """
        query = select(Conversation).where(Conversation.id == conversation_id, Conversation.user_id == user_id)
        result = await self.session.execute(query.with_for_update() if lock else query)
        return result.scalar_one_or_none()

    async def lock(self, conversation_id: UUID) -> None:
        """Hold a row lock on a conversation until the transaction ends."""
        await self.session.execute(select(Conversation.id).where(Conversation.id == conversation_id).with_for_update())

    async def list_recent(self, user_id: UUID, limit: int) -> Sequence[Conversation]:
        """Retrieve a user's conversations, most recently used first."""
        query = select(Conversation).where(Conversation.user_id == user_id)
        result = await self.session.execute(query.order_by(Conversation.updated_at.desc()).limit(limit))
        return result.scalars().all()

    async def get_messages(self, conversation_id: UUID, limit: int | None = None) -> list[Message]:
        """Retrieve the last `limit` messages with their actions, or all of them, oldest first."""
        query = select(Message).options(selectinload(Message.actions)).where(Message.conversation_id == conversation_id)
        result = await self.session.execute(query.order_by(Message.position.desc()).limit(limit))
        return list(reversed(result.scalars().all()))
