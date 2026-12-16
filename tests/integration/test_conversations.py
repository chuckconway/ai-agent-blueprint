"""Conversation storage against a real, migrated database. Run by scripts/smoke_test.py."""

import asyncio
import itertools
from datetime import UTC, datetime
from uuid import UUID

import pytest

from app.core.database.unit_of_work import AsyncUnitOfWork
from app.core.exceptions import ConflictError, ResourceNotFoundError
from app.core.models.conversation import Message, MessageStatus
from app.core.services.conversations import (
    HISTORY_BLOCK,
    HISTORY_LIMIT,
    ORPHANED_AFTER,
    finish_turn,
    get_conversation,
    list_conversations,
    start_turn,
)
from tests.integration.helpers import create_user

pytestmark = pytest.mark.integration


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


async def test_long_history_is_cut_in_blocks_so_the_start_stays_cached() -> None:
    user = await create_user()
    conversation = await exchange(user, "0", "reply 0")
    histories = []
    for number in range(1, HISTORY_LIMIT):
        turn = await start_turn(user, str(number), conversation)
        await finish_turn(turn, f"reply {number}", [], MessageStatus.COMPLETE)
        histories.append(turn.history)

    pairs = list(itertools.pairwise(histories))
    changed = [later for earlier, later in pairs if later[: len(earlier)] != earlier]
    assert len(changed) == HISTORY_LIMIT / HISTORY_BLOCK  # one per block, not one per turn
    assert all(history[0]["role"] == "user" for history in histories)
    assert max(map(len, histories)) < HISTORY_LIMIT
    assert min(map(len, changed)) == HISTORY_LIMIT - HISTORY_BLOCK + 1
    assert histories[-1][-2:] == [
        {"role": "assistant", "content": f"reply {HISTORY_LIMIT - 2}"},
        {"role": "user", "content": str(HISTORY_LIMIT - 1)},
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
