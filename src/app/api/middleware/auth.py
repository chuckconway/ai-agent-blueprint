"""JWT authentication dependencies for FastAPI."""

from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import get_settings
from app.core.identity import UserContext

security = HTTPBearer()

REQUIRED_CLAIMS = ["sub", "email", "name", "exp"]


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(security)],
) -> UserContext:
    """Validate the bearer token and return the user it identifies.

    Raises HTTPException 401 if the token is invalid, expired, or missing a claim.
    """
    settings = get_settings()
    try:
        payload = jwt.decode(
            credentials.credentials,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
            options={"require": REQUIRED_CLAIMS},
        )
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
        ) from exc
    return UserContext(user_id=payload["sub"], email=payload["email"], display_name=payload["name"])


CurrentUser = Annotated[UserContext, Depends(get_current_user)]
