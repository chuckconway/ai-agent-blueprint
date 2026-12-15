"""Main Agent facade that orchestrates tools, interceptors, and LLM adapter."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import aclosing
from uuid import UUID

from app.agent.adapters.loader import load_adapter
from app.agent.background import finish_even_if_cancelled
from app.agent.confirmation import ask_first
from app.agent.interceptors import AgentRequest, AgentResponse, InterceptorPipeline
from app.agent.prompt import SYSTEM_PROMPT
from app.agent.streaming import StreamEvent
from app.agent.tools import ToolDefinition, ToolEffect, load_tools
from app.agent.tools.execution import run_as
from app.core.config import Settings
from app.core.exceptions import ExternalServiceError
from app.core.identity import UserContext
from app.core.models.conversation import MessageStatus
from app.core.models.pending_action import PendingAction
from app.core.services import actions, conversations
from app.core.services.conversations import TURN_TIMEOUT_SECONDS, Turn


class Agent:
    """Main agent facade. Orchestrates tools, interceptors, and LLM adapter.

    A turn has two steps: `start_turn` stores the user's message, then `run` or `stream`
    produces the reply and stores it. They are separate so that a bad request fails
    before a streaming response has started.
    """

    def __init__(self, settings: Settings) -> None:
        """Initialize the agent with application settings.

        Args:
            settings: Application configuration including LLM provider details.
        """
        self.settings = settings
        self.tools = load_tools()
        self.interceptors = InterceptorPipeline()
        self._adapter = load_adapter(self._resolve_framework(), settings)

    def _resolve_framework(self) -> str:
        """Map provider to adapter framework. Currently always 'agno'."""
        return "agno"

    async def start_turn(self, message: str, user: UserContext, conversation_id: UUID | None = None) -> Turn:
        """Store the user's message and load the conversation so far.

        The message is stored as the request interceptors return it, because later
        turns replay the stored message to the model.

        Args:
            message: The user's input message.
            user: The authenticated user, who must own the conversation.
            conversation_id: The conversation to continue, or None to start one.
        """
        request = AgentRequest(message=message, conversation_id=conversation_id, user_id=user.user_id)
        request = await self.interceptors.process_request(request)
        return await conversations.start_turn(UUID(user.user_id), request.message, conversation_id)

    async def run(self, turn: Turn) -> AgentResponse:
        """Produce the reply and return it whole."""
        reply = AgentResponse(message="")
        async with aclosing(self.stream(turn)) as events:
            async for event in events:
                _record(event, reply)
        return reply

    async def stream(self, turn: Turn) -> AsyncGenerator[StreamEvent]:
        """Produce the reply as events, and store it however the turn ends.

        Yields:
            The conversation ID, then text deltas, a started and completed event for each
            tool call, and any actions that wait for the user to confirm. Text arrives in
            one piece if a response interceptor is registered.
        """
        reply = AgentResponse(message="")
        status = MessageStatus.INCOMPLETE
        hold_text = self.interceptors.has_response_interceptors
        try:
            yield StreamEvent("conversation", {"conversation_id": str(turn.conversation_id)})
            async with aclosing(self._turn_events(turn)) as events:
                async for event in events:
                    _record(event, reply)
                    if not (hold_text and event.event == "text_delta"):
                        yield event
            if hold_text:
                reply = await self.interceptors.process_response(reply)
            status = MessageStatus.COMPLETE
            if hold_text:
                yield StreamEvent("text_delta", {"content": reply.message})
        finally:
            if hold_text and status is MessageStatus.INCOMPLETE:
                reply.message = ""  # never went through the interceptors, so it must not be shown later
            await _save(turn, reply, status)

    async def _turn_events(self, turn: Turn) -> AsyncGenerator[StreamEvent]:
        """Yield the model's events, plus one for each irreversible tool that now waits for the user."""
        requested: list[PendingAction] = []
        must_ask = {tool.name for tool in self.tools if tool.effect is ToolEffect.IRREVERSIBLE}
        tools = [run_as(tool, turn.user_id) for tool in self.tools]
        tools = [ask_first(tool, turn, requested) if tool.name in must_ask else tool for tool in tools]
        async with aclosing(self._model_events(turn, tools)) as events:
            async for event in events:
                while requested:
                    yield StreamEvent("action_requested", actions.describe(requested.pop(0)))
                if event.data.get("name") in must_ask and event.data["status"] == "done":
                    event.data["status"] = "asked"  # only the stand-in ran
                yield event

    async def _model_events(self, turn: Turn, tools: list[ToolDefinition]) -> AsyncGenerator[StreamEvent]:
        """Yield the adapter's events until the turn's time is up."""
        deadline = asyncio.get_running_loop().time() + TURN_TIMEOUT_SECONDS
        async with aclosing(self._adapter.stream(SYSTEM_PROMPT, turn.history, tools)) as events:
            while True:
                try:
                    async with asyncio.timeout_at(deadline):
                        event = await anext(events)
                except StopAsyncIteration:
                    return
                except TimeoutError as exc:
                    raise ExternalServiceError("The reply took too long") from exc
                yield event


def _record(event: StreamEvent, reply: AgentResponse) -> None:
    """Add an event's text or tool call to the reply."""
    if event.event == "text_delta":
        reply.message += event.data["content"]
    elif event.event == "action_requested":
        reply.actions = [action for action in reply.actions if action["id"] != event.data["id"]] + [event.data]
    elif event.event == "tool_call_started":
        reply.tool_calls.append(event.data)
    elif event.event == "tool_call_completed":
        reply.tool_calls = [event.data if call["id"] == event.data["id"] else call for call in reply.tool_calls]


async def _save(turn: Turn, reply: AgentResponse, status: MessageStatus) -> None:
    """Store the reply, even if the client has disconnected."""
    calls = [{**call, "status": "interrupted"} if call["status"] == "running" else call for call in reply.tool_calls]
    await finish_even_if_cancelled(conversations.finish_turn(turn, reply.message, calls, status))
