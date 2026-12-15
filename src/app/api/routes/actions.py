"""Routes for deciding on the irreversible actions the agent asks for."""

from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel

from app.agent import confirmation
from app.api.core.schemas import ApiResponse
from app.api.middleware.auth import CurrentUser
from app.core.models.pending_action import ActionStatus
from app.core.services import actions

router = APIRouter()


class ActionResponse(BaseModel):
    """An action the agent asked for, and what became of it."""

    id: UUID
    tool: str
    arguments: dict[str, str]
    status: ActionStatus
    result: str | None


@router.get("/{action_id}")
async def get_action(action_id: UUID, user: CurrentUser) -> ApiResponse[ActionResponse]:
    """Get one of the user's actions."""
    action = await actions.get_action(UUID(user.user_id), action_id)
    return ApiResponse(data=ActionResponse(**actions.describe(action)))


@router.post("/{action_id}/confirm")
async def confirm_action(action_id: UUID, user: CurrentUser) -> ApiResponse[ActionResponse]:
    """Run an action and return its outcome. Only the first decision counts; later ones get a 409."""
    action = await confirmation.confirm(UUID(user.user_id), action_id)
    return ApiResponse(data=ActionResponse(**actions.describe(action)))


@router.post("/{action_id}/cancel")
async def cancel_action(action_id: UUID, user: CurrentUser) -> ApiResponse[ActionResponse]:
    """Turn an action down."""
    action = await actions.cancel_action(UUID(user.user_id), action_id)
    return ApiResponse(data=ActionResponse(**actions.describe(action)))
