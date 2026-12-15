"""Runtime adapter protocol for LLM providers."""

from collections.abc import AsyncIterator, Sequence
from typing import Protocol

from app.agent.interceptors import AgentResponse
from app.agent.streaming import StreamEvent
from app.agent.tools import ToolDefinition

type ChatMessage = dict[str, str]


class RuntimeAdapter(Protocol):
    """Connects the agent to an LLM framework.

    An adapter runs the whole turn, including any tool calls the model makes. It must
    call tools through `app.agent.tools.execution.guarded`.

    Both methods take the conversation as `{"role", "content"}` messages, oldest first,
    and raise ExternalServiceError if the provider fails.
    """

    async def invoke(self, messages: Sequence[ChatMessage], tools: Sequence[ToolDefinition]) -> AgentResponse:
        """Run a turn and return the complete response."""
        ...

    def stream(self, messages: Sequence[ChatMessage], tools: Sequence[ToolDefinition]) -> AsyncIterator[StreamEvent]:
        """Run a turn and yield text and tool events as they happen."""
        ...
