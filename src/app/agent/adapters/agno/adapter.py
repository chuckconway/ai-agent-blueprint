"""Agno SDK adapter implementation for LLM interactions."""

from collections.abc import AsyncIterator, Sequence
from typing import Any

from agno.agent import Agent as AgnoAgent
from agno.models.anthropic import Claude
from agno.models.google import Gemini
from agno.models.message import Message
from agno.models.openai import OpenAIChat
from agno.models.response import ToolExecution
from agno.run.agent import (
    RunContentEvent,
    RunErrorEvent,
    RunOutput,
    RunOutputEvent,
    ToolCallCompletedEvent,
    ToolCallStartedEvent,
)
from agno.run.base import RunStatus
from agno.tools.function import Function

from app.agent.adapters.base import ChatMessage
from app.agent.interceptors import AgentResponse
from app.agent.streaming import StreamEvent
from app.agent.tools import ToolDefinition
from app.agent.tools.execution import guarded
from app.core.config import Settings
from app.core.exceptions import ExternalServiceError

# Stops a model that keeps calling tools without answering.
MAX_TOOL_CALLS_PER_TURN = 20


class AgnoAdapter:
    """Adapter that uses the Agno SDK for LLM interactions.

    Supports Anthropic (Claude), OpenAI, and Google (Gemini) models
    via the unified Agno interface.
    """

    def __init__(self, settings: Settings) -> None:
        """Initialize with application settings for model configuration."""
        self.settings = settings

    def _get_model(self) -> Claude | OpenAIChat | Gemini:
        """Get the LLM model instance based on configured provider."""
        provider = self.settings.llm_provider
        if provider == "anthropic":
            return Claude(
                id=self.settings.llm_model,
                api_key=self.settings.anthropic_api_key,
            )
        elif provider == "openai":
            return OpenAIChat(
                id=self.settings.llm_model,
                api_key=self.settings.openai_api_key,
            )
        elif provider == "google":
            return Gemini(
                id=self.settings.llm_model,
                api_key=self.settings.google_api_key,
            )
        else:
            raise ValueError(f"Unknown LLM provider: {provider}")

    def _create_agent(self, tools: Sequence[ToolDefinition]) -> AgnoAgent:
        """Create an agent for one turn."""
        return AgnoAgent(
            model=self._get_model(),
            tools=[_to_agno_function(tool) for tool in tools],
            tool_call_limit=MAX_TOOL_CALLS_PER_TURN,
            markdown=True,
            telemetry=False,
        )

    async def invoke(self, messages: Sequence[ChatMessage], tools: Sequence[ToolDefinition]) -> AgentResponse:
        """Run a turn and return the complete response."""
        response = await self._create_agent(tools).arun(_to_agno_messages(messages))

        # Agno reports provider failures as a normal result whose content is the error text.
        if response.status == RunStatus.error:
            raise ExternalServiceError("LLM provider request failed", detail=str(response.content))

        return AgentResponse(
            message=response.content or "",
            tool_calls=[_describe_call(call) for call in response.tools or []],
        )

    async def stream(
        self, messages: Sequence[ChatMessage], tools: Sequence[ToolDefinition]
    ) -> AsyncIterator[StreamEvent]:
        """Run a turn and yield text and tool events as they happen."""
        run = self._create_agent(tools).arun(_to_agno_messages(messages), stream=True, stream_events=True)
        async for event in run:
            if isinstance(event, RunErrorEvent):
                raise ExternalServiceError("LLM provider request failed", detail=event.content)
            if translated := _translate_event(event):
                yield translated


def _to_agno_messages(messages: Sequence[ChatMessage]) -> list[Message]:
    return [Message(role=message["role"], content=message["content"]) for message in messages]


def _to_agno_function(tool: ToolDefinition) -> Function:
    """Let Agno build the schema from the signature and docstring, and keep our name and description."""
    function = Function.from_callable(guarded(tool), name=tool.name)
    function.description = tool.description
    return function


def _describe_call(call: ToolExecution) -> dict[str, Any]:
    """Describe a tool call for the client. Arguments and results stay on the server."""
    return {"id": call.tool_call_id, "name": call.tool_name, "status": "failed" if call.tool_call_error else "done"}


def _translate_event(event: RunOutputEvent | RunOutput) -> StreamEvent | None:
    """Map an Agno event to ours, or None if the client doesn't need it.

    Two events are skipped on purpose: RunCompletedEvent repeats the full reply, and
    ToolCallErrorEvent follows a ToolCallCompletedEvent that already reports the failure.
    """
    if isinstance(event, RunContentEvent) and event.content:
        return StreamEvent("text_delta", {"content": event.content})
    if isinstance(event, ToolCallStartedEvent) and event.tool:
        return StreamEvent("tool_call_started", {**_describe_call(event.tool), "status": "running"})
    if isinstance(event, ToolCallCompletedEvent) and event.tool:
        return StreamEvent("tool_call_completed", _describe_call(event.tool))
    return None
