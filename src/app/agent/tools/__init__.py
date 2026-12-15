"""Agent tools. Add a module to this package with a `@tool` function, and the agent can use it."""

import importlib
import pkgutil

from app.agent.tools.registry import ToolDefinition, ToolEffect, registry, tool

__all__ = ["ToolDefinition", "ToolEffect", "load_tools", "tool"]


def load_tools() -> list[ToolDefinition]:
    """Import every module in this package, then return the tools they registered."""
    for module in pkgutil.iter_modules(__path__):
        importlib.import_module(f"{__name__}.{module.name}")
    return registry.list_tools()
