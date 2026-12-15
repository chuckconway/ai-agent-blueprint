"""Main Agent facade that orchestrates tools, interceptors, and LLM adapter."""

from collections.abc import AsyncIterator

import structlog

from app.agent.adapters.loader import load_adapter
from app.agent.interceptors import AgentRequest, AgentResponse, InterceptorPipeline
from app.agent.streaming import StreamEvent
from app.agent.tools import ToolDefinition, ToolEffect, load_tools
from app.core.config import Settings
from app.core.identity import UserContext

logger = structlog.get_logger()


class Agent:
    """Main agent facade. Orchestrates tools, interceptors, and LLM adapter.

    This is the primary entry point for running agent interactions. It wires
    together the tool registry, interceptor pipeline, and LLM adapter into
    a cohesive execution flow.
    """

    def __init__(self, settings: Settings) -> None:
        """Initialize the agent with application settings.

        Args:
            settings: Application configuration including LLM provider details.
        """
        self.settings = settings
        self.tools = _tools_allowed_to_run(load_tools())
        self.interceptors = InterceptorPipeline()
        self._adapter = load_adapter(self._resolve_framework(), settings)

    def _resolve_framework(self) -> str:
        """Map provider to adapter framework. Currently always 'agno'."""
        return "agno"

    async def run(
        self,
        message: str,
        user_context: UserContext | None = None,
        conversation_id: str | None = None,
    ) -> AgentResponse:
        """Run the agent with a user message and return the complete response.

        Args:
            message: The user's input message.
            user_context: Authenticated user information.
            conversation_id: Optional conversation thread identifier.

        Returns:
            The agent's response after interceptor processing.
        """
        request = AgentRequest(
            message=message,
            conversation_id=conversation_id,
            user_id=user_context.user_id if user_context else None,
        )
        request = await self.interceptors.process_request(request)

        messages = [{"role": "user", "content": request.message}]

        response = await self._adapter.invoke(messages, self.tools)
        return await self.interceptors.process_response(response)

    async def stream(
        self,
        message: str,
        user_context: UserContext | None = None,
        conversation_id: str | None = None,
    ) -> AsyncIterator[StreamEvent]:
        """Stream agent response as server-sent events.

        Args:
            message: The user's input message.
            user_context: Authenticated user information.
            conversation_id: Optional conversation thread identifier.

        Yields:
            Text deltas, and a started and completed event for each tool call.
        """
        request = AgentRequest(
            message=message,
            conversation_id=conversation_id,
            user_id=user_context.user_id if user_context else None,
        )
        request = await self.interceptors.process_request(request)

        messages = [{"role": "user", "content": request.message}]

        async for event in self._adapter.stream(messages, self.tools):
            yield event


def _tools_allowed_to_run(tools: list[ToolDefinition]) -> list[ToolDefinition]:
    """Keep back irreversible tools: there is no way to ask the user to confirm one yet."""
    withheld = [tool.name for tool in tools if tool.effect is ToolEffect.IRREVERSIBLE]
    if withheld:
        logger.warning("irreversible_tools_withheld", tools=withheld)
    return [tool for tool in tools if tool.effect is not ToolEffect.IRREVERSIBLE]
