"""Boot-time configuration validation must fail fast with clear messages."""

from __future__ import annotations

from pathlib import Path

import pytest

from retainx.config.settings import load_settings
from retainx.core.exceptions import ConfigurationError
from retainx.domain.enums import Environment

VALID_DB_URL = "postgresql+psycopg://retainx:retainx@localhost:5432/retainx"
VALID_SECRET = "a-perfectly-fine-secret-0123456789-0123456789"

_MANAGED_VARS = (
    "DATABASE_URL",
    "JWT_SECRET",
    "ENVIRONMENT",
    "LOG_LEVEL",
    "SESSION_IDLE_MINUTES",
    "SESSION_ABSOLUTE_HOURS",
    "UPLOAD_MAX_MB",
    "ALEMBIC_INI",
)


@pytest.fixture()
def clean_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> pytest.MonkeyPatch:
    """Isolate from the developer's real environment and any local .env file."""
    monkeypatch.chdir(tmp_path)  # keeps Settings from picking up a repo-root .env
    for var in _MANAGED_VARS:
        monkeypatch.delenv(var, raising=False)
    return monkeypatch


def _set_required(env: pytest.MonkeyPatch) -> None:
    env.setenv("DATABASE_URL", VALID_DB_URL)
    env.setenv("JWT_SECRET", VALID_SECRET)


def test_loads_with_defaults(clean_env: pytest.MonkeyPatch) -> None:
    _set_required(clean_env)
    settings = load_settings()
    assert settings.database_url == VALID_DB_URL
    assert settings.environment is Environment.DEV
    assert settings.session_idle_minutes == 60
    assert settings.session_absolute_hours == 12
    assert settings.log_level == "INFO"
    assert settings.upload_max_mb == 50


def test_missing_database_url_fails_fast(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("JWT_SECRET", VALID_SECRET)
    with pytest.raises(ConfigurationError, match="database_url"):
        load_settings()


def test_non_postgres_url_rejected(clean_env: pytest.MonkeyPatch) -> None:
    _set_required(clean_env)
    clean_env.setenv("DATABASE_URL", "mysql://root@localhost/retainx")
    with pytest.raises(ConfigurationError, match="PostgreSQL"):
        load_settings()


def test_short_jwt_secret_rejected(clean_env: pytest.MonkeyPatch) -> None:
    _set_required(clean_env)
    clean_env.setenv("JWT_SECRET", "too-short")
    with pytest.raises(ConfigurationError, match="32"):
        load_settings()


def test_log_level_is_normalized_to_upper(clean_env: pytest.MonkeyPatch) -> None:
    _set_required(clean_env)
    clean_env.setenv("LOG_LEVEL", "debug")
    assert load_settings().log_level == "DEBUG"


def test_invalid_log_level_rejected(clean_env: pytest.MonkeyPatch) -> None:
    _set_required(clean_env)
    clean_env.setenv("LOG_LEVEL", "verbose")
    with pytest.raises(ConfigurationError, match="log_level"):
        load_settings()


def test_session_bounds_enforced(clean_env: pytest.MonkeyPatch) -> None:
    _set_required(clean_env)
    clean_env.setenv("SESSION_IDLE_MINUTES", "0")
    with pytest.raises(ConfigurationError, match="session_idle_minutes"):
        load_settings()


def test_invalid_environment_rejected(clean_env: pytest.MonkeyPatch) -> None:
    _set_required(clean_env)
    clean_env.setenv("ENVIRONMENT", "staging")
    with pytest.raises(ConfigurationError, match="environment"):
        load_settings()


def test_secret_never_appears_in_repr(clean_env: pytest.MonkeyPatch) -> None:
    _set_required(clean_env)
    settings = load_settings()
    assert VALID_SECRET not in repr(settings)
    assert VALID_SECRET not in str(settings.jwt_secret)
