"""Confirming irreversible actions against a real, migrated database. Run by scripts/smoke_test.py."""

import asyncio
import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest

from app.agent import confirmation
from app.agent.tools import ToolDefinition, ToolEffect
from app.core.database.unit_of_work import AsyncUnitOfWork
from app.core.exceptions import ConflictError, ResourceNotFoundError, ValidationError
from app.core.models.conversation import MessageStatus
from app.core.models.pending_action import PendingAction
from app.core.services import actions
from app.core.services.conversations import Turn, finish_turn, get_conversation, start_turn
from tests.integration.helpers import create_user

pytestmark = pytest.mark.integration


class Mailer:
    """An irreversible tool that records each run and then does what the test asks."""

    def __init__(self) -> None:
        self.sent: list[str] = []
        self.outcome: Callable[[], Any] = lambda: "sent"

    async def send(self, to: str) -> Any:
        """Send a message."""
        self.sent.append(to)
        await asyncio.sleep(0.05)  # long enough for a second confirmation to arrive
        return self.outcome()


@pytest.fixture()
def mailer(monkeypatch: pytest.MonkeyPatch) -> Mailer:
    mailer = Mailer()
    tool = ToolDefinition("send", "Send a message", ToolEffect.IRREVERSIBLE, mailer.send)
    monkeypatch.setattr(confirmation, "load_tools", lambda: [tool])
    return mailer


async def ask(turn: Turn, to: str = "a@example.com") -> PendingAction:
    """Call the tool as the model would, and return the stored request."""
    requested: list[PendingAction] = []
    await confirmation.ask_first(confirmation.load_tools()[0], turn, requested).func(to=to)
    return requested[0]


async def new_action() -> tuple[UUID, Turn, PendingAction]:
    user = await create_user()
    turn = await start_turn(user, "send it")
    action = await ask(turn)
    await finish_turn(turn, "Please confirm", [], MessageStatus.COMPLETE)
    return user, turn, action


async def change(action: PendingAction, **values: Any) -> None:
    async with AsyncUnitOfWork() as uow:
        stored = await uow.session.get_one(PendingAction, action.id)
        for name, value in values.items():
            setattr(stored, name, value)


async def test_action_runs_once_however_often_it_is_confirmed(mailer: Mailer) -> None:
    user, _, action = await new_action()
    assert mailer.sent == []

    results = await asyncio.gather(*(confirmation.confirm(user, action.id) for _ in range(5)), return_exceptions=True)

    assert mailer.sent == ["a@example.com"]
    assert sorted(type(result).__name__ for result in results) == ["ConflictError"] * 4 + ["PendingAction"]
    stored = await actions.get_action(user, action.id)
    assert (stored.status, stored.result) == ("done", "sent")


async def test_another_user_cannot_see_or_decide_an_action(mailer: Mailer) -> None:
    owner, _, action = await new_action()
    stranger = await create_user()

    for attempt in (actions.get_action, actions.cancel_action, confirmation.confirm):
        with pytest.raises(ResourceNotFoundError):
            await attempt(stranger, action.id)

    assert mailer.sent == []
    assert (await actions.get_action(owner, action.id)).status == "pending"


async def test_cancelled_or_expired_action_cannot_run(mailer: Mailer) -> None:
    user, _, cancelled = await new_action()
    await actions.cancel_action(user, cancelled.id)
    with pytest.raises(ConflictError):
        await confirmation.confirm(user, cancelled.id)

    user, _, expired = await new_action()
    await change(expired, expires_at=datetime.now(UTC))
    with pytest.raises(ConflictError):
        await confirmation.confirm(user, expired.id)

    assert mailer.sent == []


async def test_confirmed_action_cannot_be_cancelled(mailer: Mailer) -> None:
    user, _, action = await new_action()
    await confirmation.confirm(user, action.id)

    with pytest.raises(ConflictError):
        await actions.cancel_action(user, action.id)

    assert (await actions.get_action(user, action.id)).status == "done"


async def test_outcome_says_whether_a_failure_is_certain(mailer: Mailer, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse() -> None:
        raise ValidationError("No such address")

    def break_down() -> None:
        raise RuntimeError("password is hunter2")

    async def outcome() -> tuple[str, str | None]:
        user, _, action = await new_action()
        finished = await confirmation.confirm(user, action.id)
        return finished.status, finished.result

    mailer.outcome = refuse
    assert await outcome() == ("failed", "No such address")
    mailer.outcome = break_down
    assert await outcome() == ("unknown", confirmation.NO_CLEAR_RESULT)
    monkeypatch.setattr(confirmation, "ACTION_TIMEOUT_SECONDS", 0.01)
    assert await outcome() == ("unknown", confirmation.NO_CLEAR_RESULT)


async def test_tool_removed_while_its_card_waited(mailer: Mailer, monkeypatch: pytest.MonkeyPatch) -> None:
    user, _, action = await new_action()
    monkeypatch.setattr(confirmation, "load_tools", list)

    finished = await confirmation.confirm(user, action.id)

    assert (finished.status, finished.result) == ("failed", confirmation.TOOL_CHANGED)


async def test_outcome_is_recorded_if_the_client_disconnects(mailer: Mailer) -> None:
    user, _, action = await new_action()

    request = asyncio.create_task(confirmation.confirm(user, action.id))
    while not mailer.sent:
        await asyncio.sleep(0.001)
    request.cancel()
    await asyncio.sleep(0.2)

    assert request.cancelled()
    assert (await actions.get_action(user, action.id)).status == "done"


async def test_asking_again_moves_the_card_instead_of_adding_one(mailer: Mailer) -> None:
    user, first, action = await new_action()
    second = await start_turn(user, "yes, do it", first.conversation_id)

    again, other = await ask(second), await ask(second, to="b@example.com")

    _, messages = await get_conversation(user, first.conversation_id)
    assert [[shown.id for shown in message.actions] for message in messages] == [[], [], [], [again.id, other.id]]
    assert again.id == action.id

    await confirmation.confirm(user, action.id)
    assert (await ask(second)).id != action.id  # the first one is settled, so this is a new request


async def test_same_request_made_twice_at_once_gives_one_card(mailer: Mailer) -> None:
    user, *_ = await asyncio.gather(
        *(create_user() for _ in range(5))
    )  # opens the connections, so the requests overlap
    turn = await start_turn(user, "send it")

    asked = await asyncio.gather(*(ask(turn) for _ in range(5)))

    assert len({action.id for action in asked}) == 1


async def test_next_turn_knows_what_became_of_an_action(mailer: Mailer) -> None:
    user, turn, action = await new_action()
    await confirmation.confirm(user, action.id)

    history = (await start_turn(user, "did it work?", turn.conversation_id)).history

    assert [message["role"] for message in history] == ["user", "assistant", "user", "user"]
    assert json.loads(history[2]["content"].split(": ", 1)[1]) == {
        "tool": "send",
        "arguments": {"to": "a@example.com"},
        "status": "done",
        "result": "sent",
    }


async def test_stored_arguments_are_exact(mailer: Mailer, monkeypatch: pytest.MonkeyPatch) -> None:
    received = []

    async def pay(invoice: int, amount: float, to: str) -> None:
        received.append((invoice, amount, to))

    tool = ToolDefinition("pay", "Pay an invoice", ToolEffect.IRREVERSIBLE, pay)
    monkeypatch.setattr(confirmation, "load_tools", lambda: [tool])
    user = await create_user()
    turn = await start_turn(user, "pay it")
    requested: list[PendingAction] = []
    await confirmation.ask_first(tool, turn, requested).func(invoice=2**53 + 1, amount=1e20, to="Ann")

    stored = await actions.get_action(user, requested[0].id)
    shown = actions.describe(stored)["arguments"]
    await confirmation.confirm(user, stored.id)

    assert list(shown.items()) == [("invoice", "9007199254740993"), ("amount", "1e+20"), ("to", "Ann")]
    assert received == [(2**53 + 1, 1e20, "Ann")]
