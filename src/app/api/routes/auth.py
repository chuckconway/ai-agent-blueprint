"""Authentication routes for login and current-user retrieval."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth.factory import get_auth_provider
from app.api.auth.jwt import create_jwt_token
from app.api.middleware.auth import CurrentUser
from app.core.config import get_settings
from app.core.database.engine import get_session
from app.core.exceptions import AuthenticationError
from app.core.repositories.user import UserRepository

router = APIRouter()


class LoginRequest(BaseModel):
    """Credentials payload for the login endpoint."""

    email: str
    password: str


class UserResponse(BaseModel):
    """The user fields the frontend needs."""

    user_id: str
    email: str
    display_name: str


class LoginResponse(BaseModel):
    """Response returned on successful authentication."""

    access_token: str
    token_type: str = "bearer"  # noqa: S105 - OAuth token type, not a secret
    user: UserResponse


@router.post("/login")
async def login(request: LoginRequest, session: Annotated[AsyncSession, Depends(get_session)]) -> LoginResponse:
    """Authenticate user credentials and return a JWT token."""
    settings = get_settings()
    provider = get_auth_provider(settings)
    user = await provider.authenticate(request.email, request.password, session)
    return LoginResponse(
        access_token=create_jwt_token(user, settings),
        user=UserResponse(user_id=str(user.id), email=user.email, display_name=user.display_name),
    )


@router.get("/me")
async def get_me(token: CurrentUser, session: Annotated[AsyncSession, Depends(get_session)]) -> UserResponse:
    """Get the current user. Fails if the account is gone, so the client signs out instead of keeping a dead login."""
    user = await UserRepository(session).get_by_id(UUID(token.user_id))
    if user is None:
        raise AuthenticationError("This account no longer exists")
    return UserResponse(user_id=str(user.id), email=user.email, display_name=user.display_name)
