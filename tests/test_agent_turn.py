"""Tests for how the agent runs a turn and what it stores."""

import asyncio
from collections.abc import AsyncGenerator
from typing import Any
from uuid import uuid4

import pytest

from app.agent import facade
from app.agent.facade import Agent
from app.agent.interceptors import AgentRequest, AgentResponse
from app.agent.streaming import StreamEvent
from app.core.config import Settings
from app.core.exceptions import ExternalServiceError
from app.core.identity import UserContext, UserId
from app.core.services import conversations
from app.core.services.conversations import Turn

TURN = Turn(
    user_id=UserId(uuid4()), conversation_id=uuid4(), reply_id=uuid4(), history=[{"role": "user", "content": "hi"}]
)
HELLO = [StreamEvent("text_delta", {"content": "Hel"}), StreamEvent("text_delta", {"content": "lo"})]
TOOL_STARTED = StreamEvent("tool_call_started", {"id": "1", "name": "lookup", "status": "running"})


class FakeAdapter:
    """Yields the given events, then fails or hangs if asked to."""

    def __init__(self, events: list[StreamEvent], error: Exception | None = None, hang: bool = False) -> None:
        self.events, self.error, self.hang = events, error, hang

    async def stream(self, system_prompt: str, messages: Any, tools: Any) -> AsyncGenerator[StreamEvent]:
        for event in self.events:
            yield event
        if self.error:
            raise self.error
        if self.hang:
            await asyncio.sleep(60)


class Shout:
    """A response interceptor that changes the text."""

    async def intercept(self, response: AgentResponse) -> AgentResponse:
        response.message = response.message.upper()
        return response


@pytest.fixture()
def saved(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, ...]]:
    """Collect what is stored, as (content, tool_calls, status)."""
    calls: list[tuple[Any, ...]] = []

    async def finish_turn(turn: Turn, *reply: Any) -> None:
        await asyncio.sleep(0)  # a real save yields to the event loop, where a cancellation would land
        calls.append(reply)

    monkeypatch.setattr(conversations, "finish_turn", finish_turn)
    return calls


def agent_with(adapter: FakeAdapter) -> Agent:
    agent = Agent(Settings(anthropic_api_key="test"))
    agent._adapter = adapter
    return agent


async def collect(agent: Agent) -> list[StreamEvent]:
    return [event async for event in agent.stream(TURN)]


@pytest.mark.unit
async def test_reply_is_streamed_and_stored(saved: list[Any]) -> None:
    events = await collect(agent_with(FakeAdapter(HELLO)))

    assert events == [StreamEvent("conversation", {"conversation_id": str(TURN.conversation_id)}), *HELLO]
    assert saved == [("Hello", [], "complete")]


@pytest.mark.unit
async def test_run_returns_the_whole_reply(saved: list[Any]) -> None:
    done = StreamEvent("tool_call_completed", {"id": "1", "name": "lookup", "status": "done"})

    reply = await agent_with(FakeAdapter([TOOL_STARTED, done, *HELLO])).run(TURN)

    assert (reply.message, reply.tool_calls) == ("Hello", [done.data])
    assert saved == [("Hello", [done.data], "complete")]


@pytest.mark.unit
async def test_failed_reply_is_stored_as_incomplete(saved: list[Any]) -> None:
    agent = agent_with(FakeAdapter([TOOL_STARTED, HELLO[0]], error=ExternalServiceError("down")))

    with pytest.raises(ExternalServiceError):
        await collect(agent)

    assert saved == [("Hel", [{"id": "1", "name": "lookup", "status": "interrupted"}], "incomplete")]


@pytest.mark.unit
async def test_turn_that_takes_too_long_is_stopped(saved: list[Any], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(facade, "TURN_TIMEOUT_SECONDS", 0.05)

    with pytest.raises(ExternalServiceError, match="too long"):
        await collect(agent_with(FakeAdapter(HELLO, hang=True)))

    assert saved == [("Hello", [], "incomplete")]


@pytest.mark.unit
async def test_reply_is_stored_even_if_the_request_keeps_being_cancelled(saved: list[Any]) -> None:
    task = asyncio.create_task(collect(agent_with(FakeAdapter(HELLO, hang=True))))
    await asyncio.sleep(0.05)

    # The web server cancels again at every await, so cleanup code gets no chance to wait.
    while not task.done():
        task.cancel()
        await asyncio.sleep(0)
    await asyncio.sleep(0.05)

    assert saved == [("Hello", [], "incomplete")]


@pytest.mark.unit
async def test_response_interceptor_sees_the_text_before_the_client(saved: list[Any]) -> None:
    agent = agent_with(FakeAdapter(HELLO))
    agent.interceptors.add_response_interceptor(Shout())

    events = await collect(agent)

    assert [event.data["content"] for event in events if event.event == "text_delta"] == ["HELLO"]
    assert saved == [("HELLO", [], "complete")]


@pytest.mark.unit
async def test_text_that_missed_its_interceptor_is_not_stored(saved: list[Any]) -> None:
    agent = agent_with(FakeAdapter(HELLO, error=ExternalServiceError("down")))
    agent.interceptors.add_response_interceptor(Shout())

    with pytest.raises(ExternalServiceError):
        await collect(agent)

    assert saved == [("", [], "incomplete")]


@pytest.mark.unit
async def test_message_is_stored_as_the_request_interceptor_returns_it(monkeypatch: pytest.MonkeyPatch) -> None:
    class Redact:
        async def intercept(self, request: AgentRequest) -> AgentRequest:
            request.message = request.message.replace("hunter2", "***")
            return request

    stored = []

    async def start_turn(user_id: Any, content: str, conversation_id: Any) -> Turn:
        stored.append(content)
        return TURN

    monkeypatch.setattr(conversations, "start_turn", start_turn)
    agent = agent_with(FakeAdapter([]))
    agent.interceptors.add_request_interceptor(Redact())

    await agent.start_turn("my password is hunter2", UserContext(str(uuid4()), "a@example.com", "A"))

    assert stored == ["my password is ***"]
