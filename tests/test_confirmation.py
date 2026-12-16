"""Tests for how irreversible tools ask the user, without a database."""

from collections.abc import AsyncGenerator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest

from app.agent import confirmation
from app.agent.facade import Agent
from app.agent.streaming import StreamEvent
from app.agent.tools import ToolDefinition, ToolEffect
from app.agent.tools.execution import guarded
from app.core.config import Settings
from app.core.identity import UserId
from app.core.models.pending_action import ActionStatus, PendingAction
from app.core.services import actions, conversations
from app.core.services.conversations import Turn

TURN = Turn(
    user_id=UserId(uuid4()), conversation_id=uuid4(), reply_id=uuid4(), history=[{"role": "user", "content": "hi"}]
)


class ToolCallingAdapter:
    """Calls every tool once, the way a real adapter does."""

    async def stream(
        self, system_prompt: str, messages: Any, tools: list[ToolDefinition]
    ) -> AsyncGenerator[StreamEvent]:
        for tool in tools:
            yield StreamEvent("tool_call_started", {"id": tool.name, "name": tool.name, "status": "running"})
            answer = await guarded(tool)()
            yield StreamEvent("tool_call_completed", {"id": tool.name, "name": tool.name, "status": "done"})
            yield StreamEvent("text_delta", {"content": answer})


@pytest.mark.unit
async def test_only_irreversible_tools_ask_first(monkeypatch: pytest.MonkeyPatch) -> None:
    ran = []

    def define(effect: ToolEffect) -> ToolDefinition:
        return ToolDefinition(effect, "Does a thing", effect, lambda: ran.append(effect))

    async def request_action(conversation_id: Any, message_id: Any, tool: str, arguments: Any) -> PendingAction:
        expires_at = datetime.now(UTC) + timedelta(hours=1)
        return PendingAction(id=uuid4(), tool=tool, arguments=arguments, status="pending", expires_at=expires_at)

    async def finish_turn(*args: Any) -> None: ...

    monkeypatch.setattr("app.agent.facade.load_tools", lambda: [define(effect) for effect in ToolEffect])
    monkeypatch.setattr(actions, "request_action", request_action)
    monkeypatch.setattr(conversations, "finish_turn", finish_turn)
    agent = Agent(Settings(anthropic_api_key="test"))
    agent._adapter = ToolCallingAdapter()

    reply = await agent.run(TURN)

    assert ran == [ToolEffect.READ, ToolEffect.REVERSIBLE]
    assert [(action["tool"], action["status"]) for action in reply.actions] == [("irreversible", "pending")]
    assert [call["status"] for call in reply.tool_calls] == ["done", "done", "asked"]
    assert reply.message.endswith(confirmation.ASKED)


def send(to: list[str], on: date, copies: int = 1) -> None:
    """The tool as it was when the user was asked."""


STORED = {"to": ["a@example.com"], "on": "2026-12-15", "copies": 1}


@pytest.mark.unit
def test_card_shows_every_argument_including_defaults() -> None:
    assert confirmation._to_json(confirmation._bind(send, ["a@example.com"], on=date(2026, 12, 15))) == STORED


def renamed(recipients: list[str], on: date, copies: int = 1) -> None: ...
def new_default(to: list[str], on: date, copies: int = 1, copy_everyone: bool = True) -> None: ...
def new_type(to: list[str], on: date, copies: bool = True) -> None: ...
def new_meaning(to: list[str], on: datetime, copies: int = 1) -> None: ...


@pytest.mark.unit
@pytest.mark.parametrize("changed", [renamed, new_default, new_type, new_meaning])
def test_arguments_the_user_did_not_see_are_refused(changed: Any) -> None:
    def unchanged(func: Any) -> Any:
        return confirmation._arguments_if_unchanged(ToolDefinition("send", "", ToolEffect.IRREVERSIBLE, func), STORED)

    assert unchanged(send) == {"to": ["a@example.com"], "on": date(2026, 12, 15), "copies": 1}
    assert unchanged(changed) is None


@pytest.mark.unit
def test_time_decides_the_status_of_a_stale_action() -> None:
    now = datetime.now(UTC)
    waiting = PendingAction(status="pending", expires_at=now)
    orphaned = PendingAction(status="running", expires_at=now, started_at=now - actions.ORPHANED_AFTER)

    assert actions.current_status(waiting) is ActionStatus.EXPIRED
    assert actions.current_status(orphaned) is ActionStatus.UNKNOWN


@pytest.mark.unit
async def test_tools_run_as_the_user_whose_turn_it_is(monkeypatch: pytest.MonkeyPatch) -> None:
    async def whoami(user_id: UserId) -> str:
        return str(user_id)

    async def finish_turn(*args: Any) -> None: ...

    tool = ToolDefinition("whoami", "Say who is asking", ToolEffect.READ, whoami)
    monkeypatch.setattr("app.agent.facade.load_tools", lambda: [tool])
    monkeypatch.setattr(conversations, "finish_turn", finish_turn)
    agent = Agent(Settings(anthropic_api_key="test"))
    agent._adapter = ToolCallingAdapter()

    assert (await agent.run(TURN)).message == str(TURN.user_id)
