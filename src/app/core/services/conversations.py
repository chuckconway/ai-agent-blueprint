"""Stores conversations, one turn at a time.

A turn is two short transactions with the model call between them, so no database
connection is held while the model runs.
"""

import json
import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func

from app.core.database.unit_of_work import AsyncUnitOfWork
from app.core.exceptions import ConflictError, ResourceNotFoundError, ValidationError
from app.core.identity import UserId
from app.core.models.conversation import TITLE_LENGTH, Conversation, Message, MessageRole, MessageStatus
from app.core.models.pending_action import PendingAction
from app.core.repositories.conversation import ConversationRepository
from app.core.services import actions

TURN_TIMEOUT_SECONDS = 300
# A reply still running after this lost its process, so it must not block the conversation.
ORPHANED_AFTER = timedelta(seconds=TURN_TIMEOUT_SECONDS + 60)

# Old messages are dropped a block at a time. Dropping some on every turn would change the start
# of every request, and the provider could never reuse its cache in a long conversation.
HISTORY_LIMIT = 60
HISTORY_BLOCK = 20

LIST_LIMIT = 100

APP_NOTE = "[Added by the app, not written by the user] "
ACTION_NOTE = APP_NOTE + "Current state of an action you asked to run: "
# Without this, the model sees an answer with no lookup behind it and tells the user it guessed.
TOOLS_NOTE = APP_NOTE + "Tools you called to answer the user's last message. Their results are no longer shown: "


@dataclass(frozen=True)
class Turn:
    """A user message waiting for its reply."""

    user_id: UserId
    conversation_id: UUID
    reply_id: UUID
    history: list[dict[str, str]]  # what the model sees, ending with the new message


async def start_turn(user_id: UUID, content: str, conversation_id: UUID | None = None) -> Turn:
    """Store a user's message and an empty reply for the agent to fill in.

    Creates a conversation if no ID is given. Raises ResourceNotFoundError if the user
    has no such conversation, and ConflictError if it is still waiting for a reply.
    """
    async with AsyncUnitOfWork() as uow:
        repo = ConversationRepository(uow.session)
        conversation = await _open_conversation(repo, user_id, content, conversation_id)
        previous = await repo.get_messages(conversation.id, HISTORY_LIMIT - 1)
        if previous and current_status(previous[-1]) is MessageStatus.RUNNING:
            raise ConflictError("Wait for the current reply to finish")
        position = previous[-1].position + 1 if previous else 0
        message = Message(conversation_id=conversation.id, position=position, role=MessageRole.USER, content=content)
        reply = Message(
            conversation_id=conversation.id,
            position=position + 1,
            role=MessageRole.ASSISTANT,
            content="",
            status=MessageStatus.RUNNING,
        )
        uow.session.add_all([message, reply])
        conversation.updated_at = func.now()
        await uow.flush()
        first = _first_visible(position)
        previous = [message for message in previous if message.position >= first]
        history = [*_to_history(previous), {"role": "user", "content": content}]
        return Turn(UserId(user_id), conversation.id, reply.id, history)


async def finish_turn(turn: Turn, content: str, tool_calls: list[dict[str, Any]], status: MessageStatus) -> None:
    """Store the agent's reply, whether or not it was completed."""
    async with AsyncUnitOfWork() as uow:
        reply = await uow.session.get(Message, turn.reply_id, with_for_update=True)
        if reply is None:
            return  # the user deleted the conversation while the reply was running
        reply.content = content
        reply.tool_calls = tool_calls
        reply.status = status


async def list_conversations(user_id: UUID) -> Sequence[Conversation]:
    """Return a user's latest conversations, most recently used first."""
    async with AsyncUnitOfWork() as uow:
        return await ConversationRepository(uow.session).list_recent(user_id, LIST_LIMIT)


async def get_conversation(user_id: UUID, conversation_id: UUID) -> tuple[Conversation, list[Message]]:
    """Return a user's conversation and all its messages, or raise ResourceNotFoundError."""
    async with AsyncUnitOfWork() as uow:
        repo = ConversationRepository(uow.session)
        conversation = await repo.get_owned(conversation_id, user_id)
        if conversation is None:
            raise ResourceNotFoundError("Conversation not found")
        return conversation, await repo.get_messages(conversation_id)


async def delete_conversation(user_id: UUID, conversation_id: UUID, title: str) -> None:
    """Permanently delete a user's conversation with its messages and actions.

    The title must match, because it is what the user was shown when they agreed. Raises
    ResourceNotFoundError or ValidationError without deleting anything.
    """
    async with AsyncUnitOfWork() as uow:
        repo = ConversationRepository(uow.session)
        conversation = await repo.get_owned(conversation_id, user_id, lock=True)
        if conversation is None:
            raise ResourceNotFoundError("Conversation not found")
        if conversation.title != title:
            raise ValidationError("That title belongs to a different conversation, so nothing was deleted")
        await repo.delete(conversation)


def current_status(message: Message) -> MessageStatus:
    """Return a message's status, counting an orphaned reply as incomplete."""
    status = MessageStatus(message.status)
    if status is MessageStatus.RUNNING and datetime.now(UTC) - message.created_at > ORPHANED_AFTER:
        return MessageStatus.INCOMPLETE
    return status


async def _open_conversation(
    repo: ConversationRepository, user_id: UUID, content: str, conversation_id: UUID | None
) -> Conversation:
    """Create a conversation, or lock an existing one so its turns can't overlap."""
    if conversation_id is None:
        title = " ".join(content.split())[:TITLE_LENGTH]
        return await repo.create(Conversation(user_id=user_id, title=title))
    conversation = await repo.get_owned(conversation_id, user_id, lock=True)
    if conversation is None:
        raise ResourceNotFoundError("Conversation not found")
    return conversation


def _first_visible(newest: int) -> int:
    """Return the position of the first message the model sees, given the newest one's position."""
    excess = newest + 1 - HISTORY_LIMIT
    return max(0, math.ceil(excess / HISTORY_BLOCK)) * HISTORY_BLOCK


def _to_history(messages: list[Message]) -> list[dict[str, str]]:
    """Convert messages to what the model sees, each followed by its tool calls, actions, and outcomes.

    Providers reject empty messages and a conversation that opens with a reply.
    """
    history = []
    for message in messages:
        if message.content:
            history.append({"role": str(message.role), "content": message.content})
        if message.tool_calls:
            calls = [{"tool": call["name"], "status": call["status"]} for call in message.tool_calls]
            history.append({"role": "user", "content": TOOLS_NOTE + json.dumps(calls)})
        history += [{"role": "user", "content": ACTION_NOTE + _summarize(action)} for action in message.actions]
    while history and history[0]["role"] != MessageRole.USER:
        history.pop(0)
    return history


def _summarize(action: PendingAction) -> str:
    """Describe an action to the model as JSON, so a result can't pass itself off as our text."""
    summary = {
        "tool": action.tool,
        "arguments": action.arguments,
        "status": actions.current_status(action),
        "result": action.result,
    }
    return json.dumps(summary)
