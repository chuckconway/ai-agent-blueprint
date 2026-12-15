"""Tools for the user's own conversations. Also an example of tools that need to know the user."""

from uuid import UUID

from app.agent.tools.registry import ToolEffect, tool
from app.core.identity import UserId
from app.core.services import conversations


@tool(
    "list_conversations",
    "List the user's latest conversations, most recently used first. The current one is normally the first.",
    effect=ToolEffect.READ,
)
async def list_conversations(user_id: UserId) -> list[dict[str, str]]:
    """Return the ID and title of each conversation."""
    found = await conversations.list_conversations(user_id)
    return [{"conversation_id": str(conversation.id), "title": conversation.title} for conversation in found]


@tool(
    "delete_conversation",
    "Permanently delete one of the user's conversations. Get its ID and title from list_conversations first.",
    effect=ToolEffect.IRREVERSIBLE,
)
async def delete_conversation(user_id: UserId, title: str, conversation_id: UUID) -> str:
    """Delete a conversation and all its messages.

    Args:
        user_id: The user, filled in by the app.
        title: The conversation's exact title, so the user can recognize it.
        conversation_id: The conversation's ID.
    """
    await conversations.delete_conversation(user_id, conversation_id, title)
    return "Conversation deleted"
