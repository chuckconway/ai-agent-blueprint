"""Stores irreversible actions until the user decides, and what became of them.

Confirming is two transactions with the action between them. The first one records that
the action started, so a crash can't make it look undecided and let it run again.
"""

import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from app.core.database.unit_of_work import AsyncUnitOfWork
from app.core.exceptions import ConflictError, ResourceNotFoundError
from app.core.models.pending_action import ActionStatus, PendingAction
from app.core.repositories.conversation import ConversationRepository
from app.core.repositories.pending_action import PendingActionRepository

EXPIRES_AFTER = timedelta(hours=24)
ACTION_TIMEOUT_SECONDS = 60
# An action still running after this lost its process, so its result will never arrive.
ORPHANED_AFTER = timedelta(seconds=ACTION_TIMEOUT_SECONDS + 60)
MAX_RESULT_LENGTH = 4_000


async def request_action(
    conversation_id: UUID, message_id: UUID, tool: str, arguments: dict[str, Any]
) -> PendingAction:
    """Store an action for the user to confirm.

    If the same action is already waiting, it moves to this message. Models ask again when
    the user answers in words, and two cards would let the action run twice.
    """
    expires_at = datetime.now(UTC) + EXPIRES_AFTER
    async with AsyncUnitOfWork() as uow:
        await ConversationRepository(uow.session).lock(conversation_id)
        repo = PendingActionRepository(uow.session)
        for action in await repo.lock_waiting(conversation_id, tool):
            if action.arguments == arguments:
                action.message_id, action.expires_at = message_id, expires_at
                return action
        return await repo.create(
            PendingAction(message_id=message_id, tool=tool, arguments=arguments, expires_at=expires_at)
        )


async def start_action(user_id: UUID, action_id: UUID) -> PendingAction:
    """Claim an action so that only this caller runs it.

    Raises ResourceNotFoundError if the user has no such action, and ConflictError if it
    was already decided or has expired.
    """
    return await _decide(user_id, action_id, status=ActionStatus.RUNNING, started_at=datetime.now(UTC))


async def cancel_action(user_id: UUID, action_id: UUID) -> PendingAction:
    """Turn an action down. Raises the same errors as `start_action`."""
    return await _decide(user_id, action_id, status=ActionStatus.CANCELLED)


async def finish_action(action: PendingAction, status: ActionStatus, result: str) -> PendingAction:
    """Record what became of an action that was started.

    The stored action is gone if it deleted its own conversation. The outcome is still returned.
    """
    async with AsyncUnitOfWork() as uow:
        action = await uow.session.get(PendingAction, action.id, with_for_update=True) or action
        action.status = status
        action.result = result[:MAX_RESULT_LENGTH]
        return action


async def get_action(user_id: UUID, action_id: UUID) -> PendingAction:
    """Return a user's action, or raise ResourceNotFoundError."""
    async with AsyncUnitOfWork() as uow:
        action = await PendingActionRepository(uow.session).get_owned(action_id, user_id)
        if action is None:
            raise ResourceNotFoundError("Action not found")
        return action


def current_status(action: PendingAction) -> ActionStatus:
    """Return an action's status, taking the time that has passed into account."""
    status, now = ActionStatus(action.status), datetime.now(UTC)
    if status is ActionStatus.PENDING and now >= action.expires_at:
        return ActionStatus.EXPIRED
    if status is ActionStatus.RUNNING and action.started_at and now - action.started_at > ORPHANED_AFTER:
        return ActionStatus.UNKNOWN
    return status


def describe(action: PendingAction) -> dict[str, Any]:
    """Return an action for the client, ready for JSON.

    Arguments are sent as text, because a browser would round a large number and show the
    user something other than what will run.
    """
    return {
        "id": str(action.id),
        "tool": action.tool,
        "arguments": {
            name: value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
            for name, value in action.arguments.items()
        },
        "status": current_status(action),
        "result": action.result,
    }


async def _decide(user_id: UUID, action_id: UUID, **values: Any) -> PendingAction:
    async with AsyncUnitOfWork() as uow:
        repo = PendingActionRepository(uow.session)
        if action := await repo.decide(action_id, user_id, **values):
            return action
        if await repo.get_owned(action_id, user_id) is None:
            raise ResourceNotFoundError("Action not found")
        raise ConflictError("This action was already decided or has expired")
