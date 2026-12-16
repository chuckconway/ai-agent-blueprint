"""Tests for what the model sees of earlier turns."""

import json

import pytest

from app.core.models.conversation import Message, MessageRole
from app.core.services.conversations import TOOLS_NOTE, _to_history


def reply(content: str, *calls: tuple[str, str]) -> Message:
    tool_calls = [{"id": f"call_{name}", "name": name, "status": status} for name, status in calls]
    return Message(role=MessageRole.ASSISTANT, content=content, tool_calls=tool_calls, actions=[])


def question(content: str) -> Message:
    return Message(role=MessageRole.USER, content=content, tool_calls=[], actions=[])


@pytest.mark.unit
def test_model_sees_which_tools_an_earlier_reply_called() -> None:
    history = _to_history([question("time?"), reply("2 PM", ("get_current_time", "done"), ("search", "failed"))])

    assert [message["role"] for message in history] == ["user", "assistant", "user"]
    assert history[2]["content"].startswith(TOOLS_NOTE)
    assert json.loads(history[2]["content"].removeprefix(TOOLS_NOTE)) == [
        {"tool": "get_current_time", "status": "done"},
        {"tool": "search", "status": "failed"},
    ]


@pytest.mark.unit
def test_tool_calls_are_kept_when_the_reply_was_cut_off_before_any_text() -> None:
    history = _to_history([question("time?"), reply("", ("get_current_time", "interrupted"))])

    assert len(history) == 2
    assert "interrupted" in history[1]["content"]


@pytest.mark.unit
def test_reply_without_tools_gets_no_note() -> None:
    assert _to_history([question("hi"), reply("hello")]) == [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "hello"},
    ]
