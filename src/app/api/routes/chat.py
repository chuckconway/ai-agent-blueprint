"""Chat API routes for agent interactions."""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, StringConstraints

from app.agent.facade import Agent
from app.agent.streaming import sse_stream
from app.api.core.schemas import ApiResponse
from app.api.middleware.auth import CurrentUser
from app.api.routes.actions import ActionResponse
from app.core.config import get_settings

router = APIRouter()

MAX_MESSAGE_LENGTH = 50_000


class ChatRequest(BaseModel):
    """A new message. Leave out `conversation_id` to start a conversation."""

    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_MESSAGE_LENGTH)]
    conversation_id: UUID | None = None


class ChatReply(BaseModel):
    """A complete agent reply, and any actions that wait for the user to confirm."""

    conversation_id: UUID
    message: str
    tool_calls: list[dict[str, Any]]
    actions: list[ActionResponse]


def get_agent() -> Agent:
    """Create an Agent instance from current settings."""
    return Agent(get_settings())


@router.post("/")
async def chat(
    request: ChatRequest,
    user: CurrentUser,
) -> ApiResponse[ChatReply]:
    """Send a message and get a complete response.

    Args:
        request: The chat message and the conversation it continues, if any.
        user: Authenticated user from JWT token.

    Returns:
        ApiResponse wrapping the agent's message and any tool calls.
    """
    agent = get_agent()
    turn = await agent.start_turn(request.message, user, request.conversation_id)
    reply = await agent.run(turn)
    return ApiResponse(
        data=ChatReply(
            conversation_id=turn.conversation_id,
            message=reply.message,
            tool_calls=reply.tool_calls,
            actions=[ActionResponse(**action) for action in reply.actions],
        )
    )


@router.post("/stream")
async def chat_stream(
    request: ChatRequest,
    user: CurrentUser,
) -> StreamingResponse:
    """Stream a response via Server-Sent Events.

    Args:
        request: The chat message and the conversation it continues, if any.
        user: Authenticated user from JWT token.

    Returns:
        SSE stream: the conversation's ID, then text and tool events, then done.
    """
    agent = get_agent()
    turn = await agent.start_turn(request.message, user, request.conversation_id)
    return sse_stream(agent.stream(turn))
