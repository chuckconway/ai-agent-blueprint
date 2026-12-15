"""Tests for tool registration, execution, and which tools the agent may use."""

import traceback
from typing import Any

import pytest

from app.agent.adapters.agno.adapter import _to_agno_function
from app.agent.facade import Agent
from app.agent.tools import ToolDefinition, ToolEffect, load_tools
from app.agent.tools.execution import ToolExecutionError, guarded
from app.agent.tools.registry import ToolRegistry
from app.core.config import Settings
from app.core.exceptions import ResourceNotFoundError


def define(func: Any, effect: ToolEffect = ToolEffect.READ) -> ToolDefinition:
    return ToolDefinition("a_tool", "Does a thing", effect, func)


@pytest.mark.unit
def test_tools_in_the_package_are_found() -> None:
    assert "get_current_time" in [tool.name for tool in load_tools()]


@pytest.mark.unit
def test_two_tools_cannot_share_a_name() -> None:
    registry = ToolRegistry()
    registry.register("a", "First", effect=ToolEffect.READ)(lambda: None)

    with pytest.raises(ValueError, match="already registered"):
        registry.register("a", "Second", effect=ToolEffect.READ)(lambda: None)


@pytest.mark.unit
def test_irreversible_tools_are_withheld(monkeypatch: pytest.MonkeyPatch) -> None:
    tools = [define(lambda: None, effect) for effect in ToolEffect]
    monkeypatch.setattr("app.agent.facade.load_tools", lambda: tools)

    agent = Agent(Settings(anthropic_api_key="test"))

    assert [tool.effect for tool in agent.tools] == [ToolEffect.READ, ToolEffect.REVERSIBLE]


@pytest.mark.unit
async def test_results_reach_the_model_as_json() -> None:
    async def asynchronous() -> dict[str, Any]:
        return {"ok": True, "items": [1]}

    def synchronous() -> str:
        return "plain text"

    assert await guarded(define(asynchronous))() == '{"ok": true, "items": [1]}'
    assert await guarded(define(synchronous))() == "plain text"


@pytest.mark.unit
async def test_internal_error_is_hidden_from_the_model() -> None:
    def broken() -> None:
        raise RuntimeError("password is hunter2")

    with pytest.raises(ToolExecutionError) as error:
        await guarded(define(broken))()

    # Agno logs the traceback and sends the message to the model, so check both.
    assert "hunter2" not in "".join(traceback.format_exception(error.value))


@pytest.mark.unit
async def test_domain_error_message_reaches_the_model() -> None:
    async def missing() -> None:
        raise ResourceNotFoundError("No such invoice", detail="internal id 7")

    with pytest.raises(ToolExecutionError, match="^No such invoice$"):
        await guarded(define(missing))()


@pytest.mark.unit
def test_schema_comes_from_the_tool_signature() -> None:
    async def search(tags: list[str], limit: int = 10) -> None:
        """Search.

        Args:
            tags: Labels to match.
            limit: Most results to return.
        """

    function = _to_agno_function(define(search))
    function.process_entrypoint()

    assert (function.name, function.description) == ("a_tool", "Does a thing")
    assert function.parameters["required"] == ["tags"]
    assert function.parameters["properties"]["tags"]["type"] == "array"
    assert "Labels to match" in function.parameters["properties"]["tags"]["description"]
