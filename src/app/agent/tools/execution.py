"""Runs a tool on the model's behalf."""

import asyncio
import functools
import inspect
import json
from typing import Any

import structlog

from app.agent.tools.registry import ToolDefinition, ToolFunction
from app.core.exceptions import DomainError

logger = structlog.get_logger()


class ToolExecutionError(Exception):
    """A tool failed. The message is sent to the model, so it must be safe to show."""


class ToolCrashedError(Exception):
    """A tool stopped with an unexpected error, which is logged and not attached. It may have had an effect."""


def guarded(definition: ToolDefinition) -> ToolFunction:
    """Wrap a tool so the model gets JSON results and never sees an internal error.

    The wrapper keeps the tool's signature, which is where its schema comes from.
    """

    @functools.wraps(definition.func)
    async def run(*args: Any, **kwargs: Any) -> str:
        try:
            return await run_tool(definition, *args, **kwargs)
        except DomainError as exc:
            message = exc.message
        except ToolCrashedError:
            message = f"{definition.name} failed because of an internal error."
        # Raised outside the handlers, so the original error isn't attached to this one.
        raise ToolExecutionError(message)

    return run


async def run_tool(definition: ToolDefinition, *args: Any, **kwargs: Any) -> str:
    """Call a tool and return its result as text.

    A domain error passes through, because it is written to be shown. Any other error is
    logged and raised as ToolCrashedError.
    """
    try:
        result = await _call(definition.func, *args, **kwargs)
        return result if isinstance(result, str) else json.dumps(result, default=str)
    except DomainError:
        raise
    except Exception:  # noqa: BLE001 - outermost tool boundary, the caller must get an answer
        logger.exception("tool_failed", tool=definition.name)
    raise ToolCrashedError(definition.name)


async def _call(func: ToolFunction, *args: Any, **kwargs: Any) -> Any:
    """Call a sync or async tool without blocking the event loop."""
    if inspect.iscoroutinefunction(func):
        return await func(*args, **kwargs)
    return await asyncio.to_thread(func, *args, **kwargs)
