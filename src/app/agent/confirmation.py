"""Makes irreversible tools ask the user first, and runs them once the user agrees.

The model never gets the real function, only a stand-in that stores the request. The real
one runs only in `confirm`, which needs an authenticated user and no input from the model.
"""

import asyncio
import functools
import inspect
import json
from dataclasses import replace
from typing import Any
from uuid import UUID

import structlog
from pydantic import TypeAdapter, ValidationError, validate_call

from app.agent.background import finish_even_if_cancelled
from app.agent.tools import ToolDefinition, load_tools
from app.agent.tools.execution import ToolCrashedError, run_as, run_tool
from app.agent.tools.registry import ToolFunction
from app.core.exceptions import DomainError
from app.core.identity import UserId
from app.core.models.pending_action import ActionStatus, PendingAction
from app.core.services import actions
from app.core.services.actions import ACTION_TIMEOUT_SECONDS
from app.core.services.conversations import Turn

logger = structlog.get_logger()

ASKED = (
    "This has not happened yet. The user now sees a card with these exact details and must click Confirm on it. "
    "Tell them it is waiting for them. Don't say it is done, and don't call this tool again for the same request."
)
TOOL_CHANGED = "This action has changed since you were asked, so it didn't run. Ask for it again."
NO_CLEAR_RESULT = "This stopped unexpectedly, so it may or may not have happened. Check before you try again."


def ask_first(tool: ToolDefinition, turn: Turn, requested: list[PendingAction]) -> ToolDefinition:
    """Return a stand-in for a tool that asks the user instead of running it.

    Args:
        tool: The irreversible tool.
        turn: The turn whose reply will show the card.
        requested: Collects the stored actions, so the caller can show them.
    """

    @functools.wraps(tool.func)
    async def ask(*args: Any, **kwargs: Any) -> str:
        arguments = _to_json(_bind(tool.func, *args, **kwargs))
        requested.append(await actions.request_action(turn.conversation_id, turn.reply_id, tool.name, arguments))
        return ASKED

    return replace(tool, func=ask)


async def confirm(user_id: UUID, action_id: UUID) -> PendingAction:
    """Run an action the user agreed to, and return it with its outcome.

    Raises ResourceNotFoundError if the user has no such action, and ConflictError if it
    was already decided or has expired. A failing action is an outcome, not an error.
    """
    return await finish_even_if_cancelled(_claim_and_run(user_id, action_id))


async def _claim_and_run(user_id: UUID, action_id: UUID) -> PendingAction:
    action = await actions.start_action(user_id, action_id)
    status, result = await _run(action, UserId(user_id))
    logger.info("action_finished", action_id=str(action_id), tool=action.tool, status=status)
    return await actions.finish_action(action, status, result)


async def _run(action: PendingAction, user_id: UserId) -> tuple[ActionStatus, str]:
    """Run the real tool with the arguments the user saw."""
    tool = next((run_as(tool, user_id) for tool in load_tools() if tool.name == action.tool), None)
    arguments = _arguments_if_unchanged(tool, action.arguments) if tool else None
    if tool is None or arguments is None:
        return ActionStatus.FAILED, TOOL_CHANGED
    try:
        async with asyncio.timeout(ACTION_TIMEOUT_SECONDS):
            return ActionStatus.DONE, await run_tool(tool, **arguments)
    except DomainError as exc:
        return ActionStatus.FAILED, exc.message
    except (ToolCrashedError, TimeoutError):
        # A timeout or lost connection doesn't prove that nothing happened.
        return ActionStatus.UNKNOWN, NO_CLEAR_RESULT


def _arguments_if_unchanged(tool: ToolDefinition, stored: dict[str, Any]) -> dict[str, Any] | None:
    """Convert stored arguments back to the tool's types, or return None if they no longer mean the same.

    A deploy can change a tool while its card waits, for example by adding a parameter with
    a default that the user never saw.
    """
    try:
        arguments = _bind(tool.func, **stored)
    except ValidationError:
        return None
    # Compared as text, because Python considers True and 1 equal.
    unchanged = json.dumps(_to_json(arguments), sort_keys=True) == json.dumps(stored, sort_keys=True)
    return arguments if unchanged else None


def _bind(func: ToolFunction, *args: Any, **kwargs: Any) -> dict[str, Any]:
    """Return all the arguments a call would use, defaults included, converted to the tool's types."""
    signature = inspect.signature(func)

    @functools.wraps(func)
    def collect(*args: Any, **kwargs: Any) -> dict[str, Any]:
        bound = signature.bind(*args, **kwargs)
        bound.apply_defaults()
        return bound.arguments

    arguments: dict[str, Any] = validate_call(collect)(*args, **kwargs)
    return arguments


def _to_json(arguments: dict[str, Any]) -> dict[str, Any]:
    converted: dict[str, Any] = TypeAdapter(dict[str, Any]).dump_python(arguments, mode="json")
    return converted
