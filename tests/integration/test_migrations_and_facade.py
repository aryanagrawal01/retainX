"""Alembic migrations run cleanly, match the ORM metadata exactly, and the
readiness checks / facade report truthfully."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config as AlembicConfig
from alembic.runtime.migration import MigrationContext
from sqlalchemy.engine import Engine

from retainx.app.container import Container
from retainx.app.facade import AppFacade
from retainx.domain.entities import Base
from retainx.observability.health import readiness
from tests.conftest import SettingsFactory

pytestmark = pytest.mark.integration


@pytest.fixture()
def alembic_config(alembic_ini_path: Path, test_db_url: str) -> AlembicConfig:
    config = AlembicConfig(str(alembic_ini_path))
    config.set_main_option("sqlalchemy.url", test_db_url)
    return config


def test_upgrade_downgrade_cycle(
    alembic_config: AlembicConfig,
    db_engine: Engine,
    alembic_ini_path: Path,
    app_container: Container,
) -> None:
    try:
        command.upgrade(alembic_config, "head")
        assert readiness(db_engine, alembic_ini_path).ok

        command.downgrade(alembic_config, "base")
        report = readiness(db_engine, alembic_ini_path)
        assert not report.ok  # schema behind head must never report ready

        command.upgrade(alembic_config, "head")
        assert readiness(db_engine, alembic_ini_path).ok
    finally:
        # This test drops and recreates every table on the *shared* session
        # database, which invalidates the table OIDs cached in the pooled
        # connections other tests reuse. Restore head and dispose the pools so
        # later tests get fresh connections that see the recreated schema
        # (otherwise stale prepared statements raise "relation ... does not
        # exist" or lose table grants).
        command.upgrade(alembic_config, "head")
        app_container.engine.dispose()
        db_engine.dispose()


def _flatten(diffs: list[Any]) -> Iterator[Any]:
    for diff in diffs:
        if isinstance(diff, list):
            yield from diff
        else:
            yield diff


def _is_meaningful(diff: Any) -> bool:
    if "m1_roundtrip" in str(diff):
        return False  # test-only table registered on Base.metadata by another module
    if "uq_ml_models_one_production" in str(diff):
        # Partial unique index: PostgreSQL reflects the WHERE predicate with cast
        # syntax (status::text = 'production'::text), which never matches the
        # metadata text verbatim; the index itself is declared and migrated.
        return False
    # Enum(native_enum=False) is stored as VARCHAR + CHECK, so every such
    # column reflects back as VARCHAR and shows a spurious type diff.
    if isinstance(diff, tuple) and diff and diff[0] == "modify_type":
        return not isinstance(diff[-1], sa.Enum)
    return True


def test_migrations_match_orm_metadata(alembic_config: AlembicConfig, db_engine: Engine) -> None:
    """Handwritten migrations must produce exactly the schema the entities
    declare — this is the drift guard for every future milestone."""
    command.upgrade(alembic_config, "head")
    with db_engine.connect() as connection:
        context = MigrationContext.configure(connection, opts={"compare_type": True})
        raw_diffs = compare_metadata(context, Base.metadata)
    meaningful = [diff for diff in _flatten(raw_diffs) if _is_meaningful(diff)]
    assert meaningful == [], f"migration/entity drift detected: {meaningful}"


def test_facade_reports_live_system_health(
    alembic_config: AlembicConfig, test_db_url: str, alembic_ini_path: Path
) -> None:
    command.upgrade(alembic_config, "head")
    settings = SettingsFactory.build(database_url=test_db_url, alembic_ini=alembic_ini_path)
    container = Container(settings=settings)
    try:
        facade = AppFacade(container)
        assert facade.info.name == "RetainX"
        assert facade.info.version
        report = facade.system_health()
        assert report.ok, [f"{c.name}: {c.detail}" for c in report.checks]
    finally:
        container.shutdown()
