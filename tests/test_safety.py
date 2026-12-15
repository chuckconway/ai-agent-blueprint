"""Tests that the API only starts with settings that don't let anyone in."""

import subprocess
import sys
from secrets import token_hex
from typing import Any

import pytest

from app.api.auth import factory
from app.api.core import safety
from app.api.core.safety import refuse_unsafe_settings
from app.core.config import Settings

STRONG = token_hex(32)


def settings(**values: Any) -> Settings:
    return Settings(_env_file=None, **values)


@pytest.mark.unit
def test_published_defaults_work_in_development_only() -> None:
    refuse_unsafe_settings(settings(environment="development"))

    with pytest.raises(RuntimeError) as error:
        refuse_unsafe_settings(settings(environment="production"))

    assert "AUTH_PROVIDER=dev" in str(error.value)
    assert "JWT_SECRET_KEY" in str(error.value)


@pytest.mark.unit
def test_production_is_assumed_unless_told_otherwise(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ENVIRONMENT", raising=False)

    assert settings().environment == "production"


@pytest.mark.unit
@pytest.mark.parametrize("environment", ["development", "production"])
def test_unknown_login_is_refused_everywhere(environment: str) -> None:
    with pytest.raises(RuntimeError, match="Unknown auth provider: jwt"):
        refuse_unsafe_settings(settings(environment=environment, auth_provider="jwt", jwt_secret_key=STRONG))


@pytest.mark.unit
def test_production_starts_with_a_real_login_and_a_strong_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(safety, "get_auth_provider", lambda _: factory.DevAuthProvider())

    refuse_unsafe_settings(settings(environment="production", auth_provider="company-sso", jwt_secret_key=STRONG))
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        refuse_unsafe_settings(
            settings(environment="production", auth_provider="company-sso", jwt_secret_key=STRONG[:31])
        )


@pytest.mark.unit
@pytest.mark.parametrize(("environment", "starts"), [("development", True), ("production", False)])
def test_the_app_itself_checks(environment: str, starts: bool) -> None:
    env = {"ENVIRONMENT": environment, "AUTH_PROVIDER": "dev", "PYTHONPATH": ":".join(sys.path)}

    result = subprocess.run([sys.executable, "-c", "import app.api.main"], env=env, capture_output=True, text=True)

    assert (result.returncode == 0) is starts, result.stderr
    assert ("Refusing to start" in result.stderr) is not starts
