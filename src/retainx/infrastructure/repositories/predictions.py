"""Churn-prediction repository (append-only inference history)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from retainx.domain.entities import ChurnPrediction
from retainx.infrastructure.repositories.base import OrgScopedRepository


class SqlChurnPredictionRepository(OrgScopedRepository[ChurnPrediction]):
    def __init__(self, session: Session) -> None:
        super().__init__(session, ChurnPrediction)

    def add(self, prediction: ChurnPrediction) -> None:
        self._session.add(prediction)

    def latest_for_customer(self, org_id: UUID, customer_id: UUID) -> ChurnPrediction | None:
        return self._session.execute(
            self._scoped(org_id)
            .where(ChurnPrediction.customer_id == customer_id)
            .order_by(ChurnPrediction.predicted_at.desc(), ChurnPrediction.id.desc())
            .limit(1)
        ).scalar_one_or_none()

    def history_for_customer(
        self, org_id: UUID, customer_id: UUID, limit: int
    ) -> list[ChurnPrediction]:
        rows = (
            self._session.execute(
                self._scoped(org_id)
                .where(ChurnPrediction.customer_id == customer_id)
                .order_by(ChurnPrediction.predicted_at.desc(), ChurnPrediction.id.desc())
                .limit(limit)
            )
            .scalars()
            .all()
        )
        return list(rows)

    def latest_per_customer(self, org_id: UUID) -> list[ChurnPrediction]:
        # DISTINCT ON keeps each customer's most recent prediction in one pass.
        stmt = (
            self._scoped(org_id)
            .distinct(ChurnPrediction.customer_id)
            .order_by(
                ChurnPrediction.customer_id,
                ChurnPrediction.predicted_at.desc(),
                ChurnPrediction.id.desc(),
            )
        )
        return list(self._session.execute(stmt).scalars().all())

    def latest_predicted_at(self, org_id: UUID) -> datetime | None:
        return self._session.execute(
            select(func.max(ChurnPrediction.predicted_at)).where(ChurnPrediction.org_id == org_id)
        ).scalar_one_or_none()

    def band_distribution(self, org_id: UUID) -> Mapping[str, int]:
        # Count of customers by their latest prediction's risk band.
        latest = (
            self._scoped(org_id)
            .distinct(ChurnPrediction.customer_id)
            .order_by(
                ChurnPrediction.customer_id,
                ChurnPrediction.predicted_at.desc(),
                ChurnPrediction.id.desc(),
            )
            .subquery()
        )
        rows = self._session.execute(
            select(latest.c.risk_band, func.count()).group_by(latest.c.risk_band)
        ).all()
        return {str(band): count for band, count in rows}
