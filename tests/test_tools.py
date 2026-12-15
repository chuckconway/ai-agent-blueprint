"""Tests for tool registration, and execution."""

import traceback
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.agent.adapters.agno.adapter import _to_agno_function
from app.agent.tools import ToolDefinition, ToolEffect, load_tools
from app.agent.tools.execution import ToolExecutionError, guarded, run_as
from app.agent.tools.registry import ToolRegistry
from app.core.exceptions import ResourceNotFoundError
from app.core.identity import UserId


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


async def whoami(user_id: UserId, greeting: str, times: int = 1) -> str:
    """Say who is asking.

    Args:
        greeting: What to say.
        times: How often.
    """
    return f"{greeting * times} {user_id}"


@pytest.mark.unit
async def test_each_user_gets_their_own_id_through_agno() -> None:
    ann, bob = UserId(uuid4()), UserId(uuid4())

    # Agno caches the functions it wraps, so use the same tool for both users, more than once.
    for user in (ann, bob, ann):
        function = _to_agno_function(run_as(define(whoami), user))
        function.process_entrypoint()
        assert list(function.parameters["properties"]) == ["greeting", "times"]
        assert function.parameters["required"] == ["greeting"]
        assert function.entrypoint is not None
        assert await function.entrypoint(greeting="hi", times="2") == f"hihi {user}"


@pytest.mark.unit
async def test_model_cannot_choose_the_user() -> None:
    tool = run_as(define(whoami), UserId(uuid4()))

    with pytest.raises(ToolExecutionError):
        await guarded(tool)(greeting="hi", user_id=uuid4())


@pytest.mark.unit
async def test_synchronous_tool_gets_the_user_too() -> None:
    def sync_whoami(user_id: UserId) -> str:
        return str(user_id)

    user = UserId(uuid4())

    assert await guarded(run_as(define(sync_whoami), user))() == str(user)


@pytest.mark.unit
@pytest.mark.parametrize("hint", [UUID, str, UserId | None])
def test_tool_cannot_ask_the_model_for_the_user(hint: Any) -> None:
    def unsafe(user_id: Any) -> None: ...

    unsafe.__annotations__["user_id"] = hint

    with pytest.raises(TypeError, match="exactly `UserId`"):
        ToolRegistry().register("unsafe", "Unsafe", effect=ToolEffect.READ)(unsafe)
