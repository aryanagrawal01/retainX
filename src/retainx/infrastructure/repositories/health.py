"""Health score and org-settings repositories."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from retainx.domain.entities import HealthScore, OrgSettings
from retainx.infrastructure.repositories.base import OrgScopedRepository


class SqlHealthScoreRepository(OrgScopedRepository[HealthScore]):
    def __init__(self, session: Session) -> None:
        super().__init__(session, HealthScore)

    def add(self, score: HealthScore) -> None:
        self._session.add(score)

    def latest_for_customer(self, org_id: UUID, customer_id: UUID) -> HealthScore | None:
        return self._session.execute(
            self._scoped(org_id)
            .where(HealthScore.customer_id == customer_id)
            .order_by(HealthScore.computed_at.desc(), HealthScore.id.desc())
            .limit(1)
        ).scalar_one_or_none()

    def latest_per_customer(self, org_id: UUID) -> list[HealthScore]:
        # DISTINCT ON keeps each customer's most recent score in one pass —
        # the bulk counterpart to latest_for_customer, so list views can be
        # enriched without a query per row.
        stmt = (
            self._scoped(org_id)
            .distinct(HealthScore.customer_id)
            .order_by(
                HealthScore.customer_id,
                HealthScore.computed_at.desc(),
                HealthScore.id.desc(),
            )
        )
        return list(self._session.execute(stmt).scalars().all())

    def history_for_customer(
        self, org_id: UUID, customer_id: UUID, limit: int
    ) -> list[HealthScore]:
        rows = (
            self._session.execute(
                self._scoped(org_id)
                .where(HealthScore.customer_id == customer_id)
                .order_by(HealthScore.computed_at.desc(), HealthScore.id.desc())
                .limit(limit)
            )
            .scalars()
            .all()
        )
        return list(rows)

    def band_distribution(self, org_id: UUID) -> Mapping[str, int]:
        # Latest score per customer, then group by band — a single query.
        latest = (
            select(HealthScore.band)
            .where(HealthScore.org_id == org_id)
            .distinct(HealthScore.customer_id)
            .order_by(HealthScore.customer_id, HealthScore.computed_at.desc())
            .subquery()
        )
        rows = self._session.execute(
            select(latest.c.band, func.count()).group_by(latest.c.band)
        ).all()
        return {str(band.value): count for band, count in rows}

    def latest_computed_at(self, org_id: UUID) -> datetime | None:
        return self._session.execute(
            select(HealthScore.computed_at)
            .where(HealthScore.org_id == org_id)
            .order_by(HealthScore.computed_at.desc())
            .limit(1)
        ).scalar_one_or_none()


class SqlOrgSettingsRepository(OrgScopedRepository[OrgSettings]):
    def __init__(self, session: Session) -> None:
        super().__init__(session, OrgSettings)

    def add(self, settings: OrgSettings) -> None:
        self._session.add(settings)

    def get(self, org_id: UUID) -> OrgSettings | None:
        return self._session.execute(self._scoped(org_id)).scalar_one_or_none()
