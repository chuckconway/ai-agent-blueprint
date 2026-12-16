"""Repository for actions that wait for the user's decision."""

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Select, select, update

from app.core.models.conversation import Conversation, Message
from app.core.models.pending_action import ActionStatus, PendingAction
from app.core.repositories.base import BaseRepository


class PendingActionRepository(BaseRepository[PendingAction]):
    """Data access for pending actions. An action belongs to whoever owns its conversation."""

    model_class = PendingAction

    async def get_owned(self, action_id: UUID, user_id: UUID) -> PendingAction | None:
        """Retrieve a user's action, or None if it doesn't exist or isn't theirs."""
        query = select(PendingAction).where(
            PendingAction.id == action_id, PendingAction.message_id.in_(_messages_of(user_id))
        )
        return (await self.session.execute(query)).scalar_one_or_none()

    async def decide(self, action_id: UUID, user_id: UUID, **values: Any) -> PendingAction | None:
        """Update a user's action if it is still waiting, or return None.

        This is one statement, so only one of several simultaneous requests can succeed.
        """
        statement = (
            update(PendingAction)
            .where(
                PendingAction.id == action_id,
                PendingAction.message_id.in_(_messages_of(user_id)),
                PendingAction.status == ActionStatus.PENDING,
                PendingAction.expires_at > datetime.now(UTC),
            )
            .values(**values)
            .returning(PendingAction)
        )
        return (await self.session.execute(statement)).scalar_one_or_none()

    async def lock_waiting(self, conversation_id: UUID, tool: str) -> Sequence[PendingAction]:
        """Retrieve a conversation's undecided actions for a tool, and hold off decisions on them."""
        query = (
            select(PendingAction)
            .join(Message, Message.id == PendingAction.message_id)
            .where(
                Message.conversation_id == conversation_id,
                PendingAction.tool == tool,
                PendingAction.status == ActionStatus.PENDING,
                PendingAction.expires_at > datetime.now(UTC),
            )
            .with_for_update(of=PendingAction)
        )
        return (await self.session.execute(query)).scalars().all()


def _messages_of(user_id: UUID) -> Select[UUID]:
    return select(Message.id).join(Conversation).where(Conversation.user_id == user_id)
