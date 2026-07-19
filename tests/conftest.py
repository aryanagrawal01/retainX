"""Shared fixtures and integration-test gating.

Integration tests need PostgreSQL and are gated on ``TEST_DATABASE_URL``:
set (CI, docker) -> they run; unset -> they are skipped with a clear reason.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

from retainx.config.settings import Settings
from retainx.domain.enums import Environment

TEST_JWT_SECRET = "unit-test-secret-0123456789-0123456789-0123456789"


class SettingsFactory:
    """Build valid ``Settings`` directly (no env vars, no .env), overriding per test."""

    @staticmethod
    def build(**overrides: object) -> Settings:
        defaults: dict[str, object] = {
            "database_url": "postgresql+psycopg://user:pass@localhost:5432/unused",
            "jwt_secret": TEST_JWT_SECRET,
            "environment": Environment.TEST,
        }
        defaults.update(overrides)
        return Settings(_env_file=None, **defaults)  # type: ignore[arg-type]


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if os.environ.get("TEST_DATABASE_URL"):
        return
    skip = pytest.mark.skip(reason="TEST_DATABASE_URL not set; integration tests need PostgreSQL")
    for item in items:
        if "integration" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


@pytest.fixture(scope="session")
def alembic_ini_path(repo_root: Path) -> Path:
    return repo_root / "alembic.ini"


# --- Integration fixtures (only touched when TEST_DATABASE_URL is set) ------


@pytest.fixture(scope="session")
def test_db_url() -> str:
    return os.environ["TEST_DATABASE_URL"]


@pytest.fixture(scope="session")
def db_engine(test_db_url: str) -> Iterator[Engine]:
    engine = create_engine(test_db_url, pool_pre_ping=True)
    yield engine
    engine.dispose()
