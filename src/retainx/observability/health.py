"""Liveness/readiness checks consumed by Docker healthchecks and the UI shell.

Readiness = database reachable AND schema at the Alembic migration head
(ARCHITECTURE.md section 19.1).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from alembic.config import Config as AlembicConfig
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

CHECK_DATABASE = "database"
CHECK_MIGRATIONS = "migrations"


@dataclass(frozen=True, slots=True)
class CheckResult:
    """Outcome of a single readiness check."""

    name: str
    ok: bool
    detail: str


@dataclass(frozen=True, slots=True)
class ReadinessReport:
    """Aggregate of all readiness checks for this process."""

    checks: tuple[CheckResult, ...]

    @property
    def ok(self) -> bool:
        return all(check.ok for check in self.checks)


def check_database(engine: Engine) -> CheckResult:
    """Verify the database accepts connections and executes a trivial query."""
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        return CheckResult(CHECK_DATABASE, ok=False, detail=type(exc).__name__)
    return CheckResult(CHECK_DATABASE, ok=True, detail="connected")


def check_migrations(engine: Engine, alembic_ini: Path) -> CheckResult:
    """Verify the database schema revision matches the migration head."""
    try:
        script = ScriptDirectory.from_config(AlembicConfig(str(alembic_ini)))
        heads = set(script.get_heads())
        with engine.connect() as connection:
            current = set(MigrationContext.configure(connection).get_current_heads())
    except SQLAlchemyError as exc:
        return CheckResult(CHECK_MIGRATIONS, ok=False, detail=type(exc).__name__)
    if current == heads:
        return CheckResult(CHECK_MIGRATIONS, ok=True, detail=f"at head {sorted(heads)}")
    return CheckResult(
        CHECK_MIGRATIONS,
        ok=False,
        detail=f"current={sorted(current) or ['<none>']}, head={sorted(heads)}",
    )


def readiness(engine: Engine, alembic_ini: Path) -> ReadinessReport:
    """Run all readiness checks. Skips the migration check if the DB is down."""
    database = check_database(engine)
    if not database.ok:
        skipped = CheckResult(CHECK_MIGRATIONS, ok=False, detail="skipped: database unreachable")
        return ReadinessReport(checks=(database, skipped))
    return ReadinessReport(checks=(database, check_migrations(engine, alembic_ini)))
