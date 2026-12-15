"""Tool decorator and registry."""

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, get_args, get_type_hints

from app.core.identity import UserId

type ToolFunction = Callable[..., Any]


class ToolEffect(StrEnum):
    """What a tool can do to the world, which decides whether it may run unasked.

    Judge by what the function does, not its name. Anything that can't be undone
    or that leaves the system is IRREVERSIBLE: a hard delete, a sent message, a payment.
    """

    READ = "read"
    REVERSIBLE = "reversible"
    IRREVERSIBLE = "irreversible"


@dataclass(frozen=True)
class ToolDefinition:
    """A function the agent can call."""

    name: str
    description: str
    effect: ToolEffect
    func: ToolFunction


class ToolRegistry:
    """The tools available to the agent, by name."""

    def __init__(self) -> None:
        """Start empty."""
        self._tools: dict[str, ToolDefinition] = {}

    def register(self, name: str, description: str, *, effect: ToolEffect) -> Callable[[ToolFunction], ToolFunction]:
        """Register a function as an agent tool.

        The model sees the function's parameter types, and their descriptions from
        a Google-style "Args:" section in its docstring. It doesn't see a `user_id: UserId`
        parameter, which the app fills in.

        Args:
            name: Unique tool name.
            description: What the tool does and when to use it, written for the model.
            effect: What the tool can do. Required, so nobody adds a tool without deciding.
        """

        def decorator(func: ToolFunction) -> ToolFunction:
            if name in self._tools:
                raise ValueError(f"Tool {name!r} is already registered")
            _check_user_id(name, func)
            self._tools[name] = ToolDefinition(name, description, effect, func)
            return func

        return decorator

    def list_tools(self) -> list[ToolDefinition]:
        """Return all registered tools."""
        return list(self._tools.values())


def _check_user_id(tool_name: str, func: ToolFunction) -> None:
    """Refuse a user ID the model would fill in, which would let it act as anyone."""
    for name, hint in get_type_hints(func).items():
        if hint is not UserId and (name == "user_id" or UserId in get_args(hint)):
            raise TypeError(f"Tool {tool_name!r}: declare {name!r} as exactly `UserId`, so the app fills it in")


registry = ToolRegistry()
tool = registry.register
