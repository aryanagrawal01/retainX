"""Revenue-at-risk snapshot repository (append-only trend history, FR-RAR-03)."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session

from retainx.domain.entities import RevenueRiskSnapshot
from retainx.infrastructure.repositories.base import OrgScopedRepository


class SqlRevenueRiskSnapshotRepository(OrgScopedRepository[RevenueRiskSnapshot]):
    def __init__(self, session: Session) -> None:
        super().__init__(session, RevenueRiskSnapshot)

    def add(self, snapshot: RevenueRiskSnapshot) -> None:
        self._session.add(snapshot)

    def latest(self, org_id: UUID) -> RevenueRiskSnapshot | None:
        return self._session.execute(
            self._scoped(org_id)
            .order_by(RevenueRiskSnapshot.computed_at.desc(), RevenueRiskSnapshot.id.desc())
            .limit(1)
        ).scalar_one_or_none()

    def trend(self, org_id: UUID, since: datetime) -> list[RevenueRiskSnapshot]:
        rows = (
            self._session.execute(
                self._scoped(org_id)
                .where(RevenueRiskSnapshot.computed_at >= since)
                .order_by(RevenueRiskSnapshot.computed_at.asc())
            )
            .scalars()
            .all()
        )
        return list(rows)
