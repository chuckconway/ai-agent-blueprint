"""Tests for how the Agno adapter interprets Agno's events and results."""

from collections.abc import AsyncIterator
from typing import Any

import pytest
from agno.agent import Agent as AgnoAgent
from agno.models.response import ToolExecution
from agno.run.agent import (
    RunCompletedEvent,
    RunContentEvent,
    RunErrorEvent,
    RunOutput,
    ToolCallCompletedEvent,
    ToolCallErrorEvent,
    ToolCallStartedEvent,
)
from agno.run.base import RunStatus

from app.agent.adapters.agno.adapter import AgnoAdapter
from app.core.config import Settings
from app.core.exceptions import ExternalServiceError

MESSAGES = [{"role": "user", "content": "hi"}]


def adapter_streaming(monkeypatch: pytest.MonkeyPatch, *events: Any) -> AgnoAdapter:
    async def emit() -> AsyncIterator[Any]:
        for event in events:
            yield event

    monkeypatch.setattr(AgnoAgent, "arun", lambda *args, **kwargs: emit())
    return AgnoAdapter(Settings(anthropic_api_key="test"))


@pytest.mark.unit
async def test_stream_ignores_the_final_event_that_repeats_the_reply(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter = adapter_streaming(
        monkeypatch,
        RunContentEvent(content="Hello "),
        RunContentEvent(content="there"),
        RunCompletedEvent(content="Hello there"),
    )

    chunks = [event.data["content"] async for event in adapter.stream(MESSAGES, [])]

    assert chunks == ["Hello ", "there"]


@pytest.mark.unit
async def test_stream_raises_when_the_provider_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter = adapter_streaming(monkeypatch, RunErrorEvent(content="overloaded"))

    with pytest.raises(ExternalServiceError):
        _ = [event async for event in adapter.stream(MESSAGES, [])]


@pytest.mark.unit
async def test_invoke_raises_instead_of_returning_the_error_as_a_reply(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fail(*args: Any, **kwargs: Any) -> RunOutput:
        return RunOutput(content="overloaded", status=RunStatus.error)

    monkeypatch.setattr(AgnoAgent, "arun", fail)

    with pytest.raises(ExternalServiceError):
        await AgnoAdapter(Settings(anthropic_api_key="test")).invoke(MESSAGES, [])


@pytest.mark.unit
async def test_failed_tool_call_is_reported_once(monkeypatch: pytest.MonkeyPatch) -> None:
    call = ToolExecution(tool_call_id="t1", tool_name="lookup")
    failed = ToolExecution(tool_call_id="t1", tool_name="lookup", tool_call_error=True, result="failed")
    adapter = adapter_streaming(
        monkeypatch,
        ToolCallStartedEvent(tool=call),
        ToolCallCompletedEvent(tool=failed),
        ToolCallErrorEvent(tool=failed),
    )

    events = [(event.event, event.data) async for event in adapter.stream(MESSAGES, [])]

    assert events == [
        ("tool_call_started", {"id": "t1", "name": "lookup", "status": "running"}),
        ("tool_call_completed", {"id": "t1", "name": "lookup", "status": "failed"}),
    ]
