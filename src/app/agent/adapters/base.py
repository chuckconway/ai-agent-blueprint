"""Runtime adapter protocol for LLM providers."""

from collections.abc import AsyncGenerator, Sequence
from typing import Protocol

from app.agent.streaming import StreamEvent
from app.agent.tools import ToolDefinition

type ChatMessage = dict[str, str]


class RuntimeAdapter(Protocol):
    """Connects the agent to an LLM framework.

    An adapter runs the whole turn, including any tool calls the model makes. It must
    call tools through `app.agent.tools.execution.guarded`.

    It should let the provider cache the unchanged start of each request, and log
    `llm_usage` with the cached tokens, so that a broken cache shows.
    """

    def stream(
        self, system_prompt: str, messages: Sequence[ChatMessage], tools: Sequence[ToolDefinition]
    ) -> AsyncGenerator[StreamEvent]:
        """Run a turn and yield text and tool events as they happen.

        Takes the conversation as `{"role", "content"}` messages, oldest first.
        Raises ExternalServiceError if the provider fails.
        """
        ...
