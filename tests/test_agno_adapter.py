"""Tests for how the Agno adapter interprets Agno's events and results."""

import json
from collections.abc import AsyncIterator
from typing import Any

import anthropic
import httpx2
import pytest
from agno.agent import Agent as AgnoAgent
from agno.metrics import RunMetrics
from agno.models.response import ToolExecution
from agno.run.agent import (
    RunCompletedEvent,
    RunContentEvent,
    RunErrorEvent,
    ToolCallCompletedEvent,
    ToolCallErrorEvent,
    ToolCallStartedEvent,
)
from structlog.testing import capture_logs

from app.agent.adapters.agno.adapter import AgnoAdapter
from app.agent.prompt import SYSTEM_PROMPT
from app.agent.tools import load_tools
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

    chunks = [event.data["content"] async for event in adapter.stream("Be helpful.", MESSAGES, [])]

    assert chunks == ["Hello ", "there"]


@pytest.mark.unit
async def test_stream_raises_when_the_provider_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter = adapter_streaming(monkeypatch, RunErrorEvent(content="overloaded"))

    with pytest.raises(ExternalServiceError):
        _ = [event async for event in adapter.stream("Be helpful.", MESSAGES, [])]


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

    events = [(event.event, event.data) async for event in adapter.stream("Be helpful.", MESSAGES, [])]

    assert events == [
        ("tool_call_started", {"id": "t1", "name": "lookup", "status": "running"}),
        ("tool_call_completed", {"id": "t1", "name": "lookup", "status": "failed"}),
    ]


async def requests_sent_for(system_prompt: str, messages: list[dict[str, str]]) -> list[dict[str, Any]]:
    """Run a turn against a provider that rejects everything, and return the request bodies."""
    sent = []

    def reject(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        return httpx2.Response(400, json={"type": "error", "error": {"type": "invalid_request_error", "message": "no"}})

    adapter = AgnoAdapter(Settings(anthropic_api_key="test", llm_provider="anthropic"))
    model = adapter._get_model()
    model.async_client = anthropic.AsyncAnthropic(
        api_key="test", http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(reject))
    )
    adapter._get_model = lambda: model  # type: ignore[method-assign]
    with pytest.raises(ExternalServiceError):
        _ = [event async for event in adapter.stream(system_prompt, messages, load_tools())]
    return sent


@pytest.mark.unit
async def test_requests_mark_the_prompt_and_the_conversation_for_caching() -> None:
    [request] = await requests_sent_for("Keep $$ and {user_id} as they are.", MESSAGES)

    marker = {"type": "ephemeral"}
    assert request["system"] == [
        {"type": "text", "text": "Keep $$ and {user_id} as they are.", "cache_control": marker}
    ]
    assert request["cache_control"] == marker  # moves to the last message by itself


@pytest.mark.unit
async def test_next_turn_starts_with_exactly_the_same_request() -> None:
    reply, question = {"role": "assistant", "content": "hello"}, {"role": "user", "content": "and now?"}

    [first] = await requests_sent_for(SYSTEM_PROMPT, MESSAGES)
    [second] = await requests_sent_for(SYSTEM_PROMPT, [*MESSAGES, reply, question])

    assert second["tools"] == first["tools"]
    assert second["system"] == first["system"]
    assert second["messages"][: len(first["messages"])] == first["messages"]


@pytest.mark.unit
async def test_cached_tokens_are_logged(monkeypatch: pytest.MonkeyPatch) -> None:
    usage = RunMetrics(input_tokens=5, output_tokens=7, cache_read_tokens=900, cache_write_tokens=30)
    adapter = adapter_streaming(monkeypatch, RunCompletedEvent(content="Hi", metrics=usage))

    with capture_logs() as logs:
        _ = [event async for event in adapter.stream("Be helpful.", MESSAGES, [])]

    assert [(log["event"], log["cache_read_tokens"], log["cache_write_tokens"]) for log in logs] == [
        ("llm_usage", 900, 30)
    ]
