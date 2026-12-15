"""Tests for JWT creation and validation."""

import uuid
from datetime import UTC, datetime, timedelta
from secrets import token_hex

import jwt
import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

from app.api.auth.jwt import create_jwt_token
from app.api.middleware.auth import get_current_user
from app.core.config import Settings, get_settings
from app.core.models.user import User

SECRET = token_hex(32)


@pytest.fixture(autouse=True)
def settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    """Use a known signing secret."""
    monkeypatch.setenv("JWT_SECRET_KEY", SECRET)
    return get_settings()


def bearer(token: str) -> HTTPAuthorizationCredentials:
    return HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)


def signed(secret: str = SECRET, **overrides: object) -> str:
    claims = {"sub": "1", "email": "a@example.com", "name": "A", "exp": datetime.now(UTC) + timedelta(minutes=5)}
    claims.update(overrides)
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, secret, algorithm="HS256")


@pytest.mark.unit
async def test_created_token_identifies_the_user(settings: Settings) -> None:
    user = User(id=uuid.uuid4(), email="a@example.com", display_name="A")

    context = await get_current_user(bearer(create_jwt_token(user, settings)))

    assert (context.user_id, context.email, context.display_name) == (str(user.id), "a@example.com", "A")


@pytest.mark.unit
@pytest.mark.parametrize(
    "token",
    [
        pytest.param(signed(secret=token_hex(32)), id="wrong secret"),
        pytest.param(signed(exp=datetime.now(UTC) - timedelta(minutes=1)), id="expired"),
        pytest.param(signed(exp=None), id="never expires"),
        pytest.param(signed(email=None), id="missing claim"),
        pytest.param("not-a-token", id="malformed"),
    ],
)
async def test_bad_token_is_rejected(token: str) -> None:
    with pytest.raises(HTTPException) as error:
        await get_current_user(bearer(token))

    assert error.value.status_code == 401
