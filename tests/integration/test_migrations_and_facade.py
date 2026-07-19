"""Alembic migrations run cleanly and readiness/facade report truthfully."""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy.engine import Engine

from retainx.app.container import Container
from retainx.app.facade import AppFacade
from retainx.observability.health import readiness
from tests.conftest import SettingsFactory

pytestmark = pytest.mark.integration


@pytest.fixture()
def alembic_config(alembic_ini_path: Path, test_db_url: str) -> AlembicConfig:
    config = AlembicConfig(str(alembic_ini_path))
    config.set_main_option("sqlalchemy.url", test_db_url)
    return config


def test_upgrade_downgrade_cycle(
    alembic_config: AlembicConfig, db_engine: Engine, alembic_ini_path: Path
) -> None:
    command.upgrade(alembic_config, "head")
    assert readiness(db_engine, alembic_ini_path).ok

    command.downgrade(alembic_config, "base")
    report = readiness(db_engine, alembic_ini_path)
    assert not report.ok  # schema behind head must never report ready

    command.upgrade(alembic_config, "head")
    assert readiness(db_engine, alembic_ini_path).ok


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
