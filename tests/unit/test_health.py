"""Readiness-check behavior without requiring PostgreSQL (SQLite stand-in)."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import create_engine

from retainx.observability.health import (
    CHECK_DATABASE,
    CHECK_MIGRATIONS,
    check_database,
    check_migrations,
    readiness,
)


def _sqlite_engine():  # noqa: ANN202  # return type is Engine; kept terse for tests
    return create_engine("sqlite://")


def _unreachable_engine():  # noqa: ANN202
    # Port 9 (discard) is never running a PostgreSQL server locally.
    return create_engine(
        "postgresql+psycopg://nobody:nothing@127.0.0.1:9/nodb",
        connect_args={"connect_timeout": 1},
    )


def test_database_check_ok() -> None:
    result = check_database(_sqlite_engine())
    assert result.ok
    assert result.name == CHECK_DATABASE


def test_database_check_failure_reports_error_type() -> None:
    result = check_database(_unreachable_engine())
    assert not result.ok
    assert result.detail  # error class name, never a raw stack trace


def test_migrations_check_detects_out_of_date_schema(alembic_ini_path: Path) -> None:
    # A fresh database has no alembic_version table -> current revision is
    # empty -> must NOT report ready.
    result = check_migrations(_sqlite_engine(), alembic_ini_path)
    assert result.name == CHECK_MIGRATIONS
    assert not result.ok
    assert "<none>" in result.detail


def test_readiness_skips_migration_check_when_db_down(alembic_ini_path: Path) -> None:
    report = readiness(_unreachable_engine(), alembic_ini_path)
    assert not report.ok
    names = [c.name for c in report.checks]
    assert names == [CHECK_DATABASE, CHECK_MIGRATIONS]
    assert "skipped" in report.checks[1].detail


def test_readiness_aggregates_all_checks(alembic_ini_path: Path) -> None:
    report = readiness(_sqlite_engine(), alembic_ini_path)
    # DB up but schema not at head -> overall not ready.
    assert report.checks[0].ok
    assert not report.checks[1].ok
    assert not report.ok
