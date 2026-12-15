"""Conversation storage against a real, migrated database. Run by scripts/smoke_test.py."""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from app.core.database import engine
from app.core.database.unit_of_work import AsyncUnitOfWork
from app.core.exceptions import ConflictError, ResourceNotFoundError
from app.core.models.conversation import Message, MessageStatus
from app.core.models.user import User
from app.core.services.conversations import (
    HISTORY_LIMIT,
    ORPHANED_AFTER,
    finish_turn,
    get_conversation,
    list_conversations,
    start_turn,
)

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
async def fresh_engine() -> AsyncIterator[None]:
    """Give each test its own engine, because connections belong to one event loop."""
    yield
    await engine.get_engine().dispose()
    engine._engine = engine._session_factory = None


async def create_user() -> UUID:
    async with AsyncUnitOfWork() as uow:
        user = User(email=f"{uuid4()}@example.com", display_name="Test")
        uow.session.add(user)
        await uow.flush()
        return user.id


async def exchange(user: UUID, message: str, reply: str, conversation: UUID | None = None) -> UUID:
    """Complete one turn and return its conversation."""
    turn = await start_turn(user, message, conversation)
    await finish_turn(turn, reply, [], MessageStatus.COMPLETE if reply else MessageStatus.INCOMPLETE)
    return turn.conversation_id


async def test_next_turn_sees_the_conversation_so_far() -> None:
    user = await create_user()
    conversation = await exchange(user, "first", "one")
    await exchange(user, "second", "", conversation)  # failed without any text

    turn = await start_turn(user, "third", conversation)

    assert turn.history == [
        {"role": "user", "content": "first"},
        {"role": "assistant", "content": "one"},
        {"role": "user", "content": "second"},
        {"role": "user", "content": "third"},
    ]


async def test_long_history_is_cut_to_start_with_a_user_message() -> None:
    user = await create_user()
    conversation = await exchange(user, "0", "reply 0")
    for number in range(1, HISTORY_LIMIT):
        await exchange(user, str(number), f"reply {number}", conversation)

    turn = await start_turn(user, "last", conversation)

    assert len(turn.history) <= HISTORY_LIMIT
    assert turn.history[0]["role"] == "user"
    assert turn.history[-2:] == [
        {"role": "assistant", "content": f"reply {HISTORY_LIMIT - 1}"},
        {"role": "user", "content": "last"},
    ]


async def test_another_users_conversation_looks_like_it_does_not_exist() -> None:
    owner, stranger = await create_user(), await create_user()
    conversation = await exchange(owner, "private", "reply")

    with pytest.raises(ResourceNotFoundError):
        await get_conversation(stranger, conversation)
    with pytest.raises(ResourceNotFoundError):
        await start_turn(stranger, "let me in", conversation)

    assert await list_conversations(stranger) == []
    _, messages = await get_conversation(owner, conversation)
    assert [message.content for message in messages] == ["private", "reply"]


async def test_only_one_of_several_simultaneous_messages_is_accepted() -> None:
    user = await create_user()
    conversation = await exchange(user, "first", "one")

    results = await asyncio.gather(
        *(start_turn(user, f"message {number}", conversation) for number in range(5)), return_exceptions=True
    )

    assert sorted(type(result).__name__ for result in results) == ["ConflictError"] * 4 + ["Turn"]
    _, messages = await get_conversation(user, conversation)
    assert [message.position for message in messages] == [0, 1, 2, 3]


async def test_reply_orphaned_by_a_crash_does_not_block_the_conversation() -> None:
    user = await create_user()
    turn = await start_turn(user, "first")
    with pytest.raises(ConflictError):
        await start_turn(user, "too soon", turn.conversation_id)

    async with AsyncUnitOfWork() as uow:
        reply = await uow.session.get_one(Message, turn.reply_id)
        reply.created_at = datetime.now(UTC) - ORPHANED_AFTER

    await start_turn(user, "second", turn.conversation_id)


async def test_conversations_are_listed_by_last_use() -> None:
    user = await create_user()
    older = await exchange(user, "  older\n title ", "reply")
    newer = await exchange(user, "x" * 500, "reply")
    assert [found.id for found in await list_conversations(user)] == [newer, older]

    await exchange(user, "again", "reply", older)

    found = await list_conversations(user)
    assert [(one.id, one.title) for one in found] == [(older, "older title"), (newer, "x" * 100)]
