"""The conversation tools, run the way the agent runs them, against a real database."""

import json
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.agent import confirmation
from app.agent.tools import ToolDefinition, load_tools
from app.agent.tools.execution import run_as, run_tool
from app.core.exceptions import ResourceNotFoundError
from app.core.identity import UserId
from app.core.models.conversation import MessageStatus
from app.core.models.pending_action import PendingAction
from app.core.services.conversations import Turn, finish_turn, get_conversation, start_turn
from tests.integration.helpers import create_user

pytestmark = pytest.mark.integration


def tool_for(user: UUID, name: str) -> ToolDefinition:
    return run_as(next(tool for tool in load_tools() if tool.name == name), UserId(user))


async def delete(turn: Turn, **arguments: Any) -> PendingAction:
    """Ask for a deletion in a turn, and confirm it."""
    requested: list[PendingAction] = []
    await confirmation.ask_first(tool_for(turn.user_id, "delete_conversation"), turn, requested).func(**arguments)
    assert "user_id" not in requested[0].arguments
    return await confirmation.confirm(turn.user_id, requested[0].id)


async def test_user_only_sees_their_own_conversations() -> None:
    user, stranger = await create_user(), await create_user()
    turn = await start_turn(user, "mine")
    await start_turn(stranger, "theirs")

    listed = json.loads(await run_tool(tool_for(user, "list_conversations")))

    assert listed == [{"conversation_id": str(turn.conversation_id), "title": "mine"}]


async def test_confirmed_deletion_removes_only_that_conversation() -> None:
    user = await create_user()
    old, turn = await start_turn(user, "old"), await start_turn(user, "delete the old one")

    finished = await delete(turn, conversation_id=old.conversation_id, title="old")

    assert (finished.status, finished.result) == ("done", "Conversation deleted")
    with pytest.raises(ResourceNotFoundError):
        await get_conversation(user, old.conversation_id)
    await get_conversation(user, turn.conversation_id)


async def test_nothing_is_deleted_if_the_card_was_wrong_or_the_owner_differs() -> None:
    user, stranger = await create_user(), await create_user()
    theirs, turn = await start_turn(stranger, "theirs"), await start_turn(user, "mine")

    stolen = await delete(turn, conversation_id=theirs.conversation_id, title="theirs")
    mislabelled = await delete(turn, conversation_id=turn.conversation_id, title="something else")
    missing = await delete(turn, conversation_id=uuid4(), title="mine")

    assert [action.status for action in (stolen, mislabelled, missing)] == ["failed"] * 3
    await get_conversation(stranger, theirs.conversation_id)
    await get_conversation(user, turn.conversation_id)


async def test_conversation_can_delete_itself_while_replying() -> None:
    turn = await start_turn(await create_user(), "delete this")

    finished = await delete(turn, conversation_id=turn.conversation_id, title="delete this")
    await finish_turn(turn, "Done", [], MessageStatus.COMPLETE)

    assert (finished.status, finished.result) == ("done", "Conversation deleted")
    with pytest.raises(ResourceNotFoundError):
        await get_conversation(turn.user_id, turn.conversation_id)
