"""Environment-driven application settings (12-factor).

Every variable is documented in ``.env.example``. Construction validates all
values; the application refuses to boot on missing or invalid configuration
(ARCHITECTURE.md section 19.1).
"""

from __future__ import annotations

from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic import ValidationError as PydanticValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from retainx.core.exceptions import ConfigurationError
from retainx.domain.enums import Environment

_DB_URL_PREFIXES = ("postgresql+psycopg://", "postgresql://")
_LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})
MIN_JWT_SECRET_LENGTH = 32


class Settings(BaseSettings):
    """Validated runtime configuration for one RetainX process."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "RetainX"
    environment: Environment = Environment.DEV

    database_url: str
    jwt_secret: SecretStr

    # Session policy (FR-AUTH-03); bounds keep misconfiguration from
    # silently disabling expiry.
    session_idle_minutes: int = Field(default=60, ge=5, le=1440)
    session_absolute_hours: int = Field(default=12, ge=1, le=168)

    log_level: str = "INFO"
    upload_max_mb: int = Field(default=50, ge=1, le=500)

    # bcrypt work factor (NFR-07 requires >= 12).
    bcrypt_rounds: int = Field(default=12, ge=12, le=16)

    # Root of the on-disk file store (uploads, error reports, model/report
    # artifacts). Org-partitioned subdirectories live under here (section 18).
    data_dir: Path = Path("var")

    # Path to alembic.ini, used by readiness checks to compare the database
    # revision against the migration head.
    alembic_ini: Path = Path("alembic.ini")

    # Gemini API key for the Copilot's LLM-backed answer phrasing/NL intent
    # fallback (FR-COP). Optional: when unset, Copilot falls back to its
    # existing deterministic keyword-matched answers unchanged.
    gemini_api_key: SecretStr | None = None
    gemini_model: str = "gemini-3.6-flash"

    @field_validator("database_url")
    @classmethod
    def _validate_database_url(cls, value: str) -> str:
        if not value.startswith(_DB_URL_PREFIXES):
            raise ValueError(
                f"database_url must start with one of {_DB_URL_PREFIXES} (PostgreSQL only)"
            )
        return value

    @field_validator("jwt_secret")
    @classmethod
    def _validate_jwt_secret(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < MIN_JWT_SECRET_LENGTH:
            raise ValueError(f"jwt_secret must be at least {MIN_JWT_SECRET_LENGTH} characters")
        return value

    @field_validator("log_level")
    @classmethod
    def _validate_log_level(cls, value: str) -> str:
        upper = value.upper()
        if upper not in _LOG_LEVELS:
            raise ValueError(f"log_level must be one of {sorted(_LOG_LEVELS)}")
        return upper


def load_settings() -> Settings:
    """Build ``Settings`` from the environment, failing fast with a clean error.

    Raises:
        ConfigurationError: when required variables are missing or invalid.
    """
    try:
        return Settings()  # required fields are supplied by the environment
    except PydanticValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(loc) for loc in err['loc'])}: {err['msg']}" for err in exc.errors()
        )
        raise ConfigurationError(f"Invalid configuration: {problems}") from exc
