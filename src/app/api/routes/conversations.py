"""Routes for reading stored conversations."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict

from app.api.core.schemas import ApiResponse
from app.api.middleware.auth import CurrentUser
from app.api.routes.actions import ActionResponse
from app.core.models.conversation import MessageRole, MessageStatus
from app.core.services import actions, conversations

router = APIRouter()


class ConversationResponse(BaseModel):
    """A conversation in the list."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str


class MessageResponse(BaseModel):
    """A stored message."""

    role: MessageRole
    content: str
    tool_calls: list[dict[str, Any]]
    actions: list[ActionResponse]
    status: MessageStatus


class ConversationDetailResponse(ConversationResponse):
    """A conversation and all its messages, oldest first."""

    messages: list[MessageResponse]


@router.get("/")
async def list_conversations(user: CurrentUser) -> ApiResponse[list[ConversationResponse]]:
    """List the user's latest conversations, most recently used first."""
    found = await conversations.list_conversations(UUID(user.user_id))
    return ApiResponse(data=[ConversationResponse.model_validate(conversation) for conversation in found])


@router.get("/{conversation_id}")
async def get_conversation(conversation_id: UUID, user: CurrentUser) -> ApiResponse[ConversationDetailResponse]:
    """Get one of the user's conversations with its messages."""
    conversation, messages = await conversations.get_conversation(UUID(user.user_id), conversation_id)
    return ApiResponse(
        data=ConversationDetailResponse(
            id=conversation.id,
            title=conversation.title,
            messages=[
                MessageResponse(
                    role=MessageRole(message.role),
                    content=message.content,
                    tool_calls=message.tool_calls,
                    actions=[ActionResponse(**actions.describe(action)) for action in message.actions],
                    status=conversations.current_status(message),
                )
                for message in messages
            ],
        )
    )
