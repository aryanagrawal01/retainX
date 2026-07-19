"""Application facade: the single entry point the UI is allowed to import.

Streamlit pages call typed facade methods and receive DTOs/dataclasses —
never ORM entities, sessions, or repositories (ARCHITECTURE.md section 11.1).
"""

from __future__ import annotations

from dataclasses import dataclass

import retainx
from retainx.app.container import Container
from retainx.domain.enums import Environment
from retainx.observability.health import ReadinessReport, readiness


@dataclass(frozen=True, slots=True)
class AppInfo:
    """Static facts about this running instance, for the UI shell."""

    name: str
    version: str
    environment: Environment


class AppFacade:
    """Facade over the service layer. Grows one surface per milestone."""

    def __init__(self, container: Container) -> None:
        self._container = container

    @property
    def info(self) -> AppInfo:
        settings = self._container.settings
        return AppInfo(
            name=settings.app_name,
            version=retainx.__version__,
            environment=settings.environment,
        )

    def system_health(self) -> ReadinessReport:
        """Live readiness of this instance (database, migrations)."""
        return readiness(self._container.engine, self._container.settings.alembic_ini)
