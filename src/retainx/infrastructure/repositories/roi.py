"""ROI scenario repository (FR-ROI-03)."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from retainx.domain.entities import RoiScenario
from retainx.infrastructure.repositories.base import OrgScopedRepository


class SqlRoiScenarioRepository(OrgScopedRepository[RoiScenario]):
    def __init__(self, session: Session) -> None:
        super().__init__(session, RoiScenario)

    def add(self, scenario: RoiScenario) -> None:
        self._session.add(scenario)

    def get(self, org_id: UUID, scenario_id: UUID) -> RoiScenario | None:
        return self._session.execute(
            self._scoped(org_id).where(RoiScenario.id == scenario_id)
        ).scalar_one_or_none()

    def list_all(self, org_id: UUID) -> list[RoiScenario]:
        rows = (
            self._session.execute(self._scoped(org_id).order_by(RoiScenario.created_at.desc()))
            .scalars()
            .all()
        )
        return list(rows)
