"""Dependency-injection container (hand-rolled, no framework).

Owns process-wide resources: settings, logging, engine, session factory,
clock. Services are wired here as they land in later milestones; nothing
outside this module instantiates infrastructure concretions
(ARCHITECTURE.md section 13.3).
"""

from __future__ import annotations

from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from retainx.config.settings import Settings, load_settings
from retainx.core.time import Clock, SystemClock
from retainx.infrastructure.db.engine import create_db_engine
from retainx.infrastructure.db.session import SqlAlchemyUnitOfWork, create_session_factory
from retainx.observability.logging import configure_logging, get_logger


class Container:
    """Process-wide object graph. Build once per process (or Streamlit session)."""

    def __init__(self, settings: Settings | None = None, clock: Clock | None = None) -> None:
        self.settings: Settings = settings if settings is not None else load_settings()
        configure_logging(self.settings)
        self.clock: Clock = clock if clock is not None else SystemClock()
        self.engine: Engine = create_db_engine(self.settings)
        self.session_factory: sessionmaker[Session] = create_session_factory(self.engine)
        get_logger(__name__).info(
            "container_initialized",
            environment=self.settings.environment.value,
            app=self.settings.app_name,
        )

    def unit_of_work(self) -> SqlAlchemyUnitOfWork:
        """New unit of work for one service use case."""
        return SqlAlchemyUnitOfWork(self.session_factory)

    def shutdown(self) -> None:
        """Release pooled connections. Idempotent."""
        self.engine.dispose()
