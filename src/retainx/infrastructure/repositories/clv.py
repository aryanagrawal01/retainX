"""CLV repositories: training-data assembly and append-only prediction history.

Mirrors ``training.py``/``predictions.py`` (churn) exactly, substituting a
forward-365-day revenue sum (via a correlated subquery) for the churn outcome.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from retainx.domain.entities import ClvPrediction, FeatureSnapshot, Transaction
from retainx.domain.enums import TransactionType
from retainx.domain.read_models import ClvTrainingSnapshotRow
from retainx.infrastructure.repositories.base import OrgScopedRepository

# Transaction types that count as revenue for the CLV label — the same
# revenue-positive set the feature registry uses for RFM (FEATURE_ENGINEERING
# registry._ORDER_TYPES).
_REVENUE_TYPES = (TransactionType.PURCHASE, TransactionType.RENEWAL, TransactionType.UPGRADE)
_FORWARD_WINDOW_DAYS = 365


class SqlClvTrainingDataRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def load_training_rows(
        self, org_id: UUID, feature_set_version: str
    ) -> list[ClvTrainingSnapshotRow]:
        forward_revenue = (
            select(func.coalesce(func.sum(Transaction.amount), 0))
            .where(
                Transaction.org_id == FeatureSnapshot.org_id,
                Transaction.customer_id == FeatureSnapshot.customer_id,
                Transaction.type.in_(_REVENUE_TYPES),
                Transaction.occurred_at > FeatureSnapshot.computed_at,
                Transaction.occurred_at
                <= FeatureSnapshot.computed_at + timedelta(days=_FORWARD_WINDOW_DAYS),
            )
            .correlate(FeatureSnapshot)
            .scalar_subquery()
        )
        stmt = (
            select(
                FeatureSnapshot.id,
                FeatureSnapshot.customer_id,
                FeatureSnapshot.feature_set_version,
                FeatureSnapshot.computed_at,
                FeatureSnapshot.features,
                forward_revenue,
            )
            .where(
                FeatureSnapshot.org_id == org_id,
                FeatureSnapshot.feature_set_version == feature_set_version,
            )
            .order_by(FeatureSnapshot.computed_at.asc(), FeatureSnapshot.id.asc())
        )
        return [
            ClvTrainingSnapshotRow(
                snapshot_id=snapshot_id,
                customer_id=customer_id,
                feature_set_version=fsv,
                computed_at=computed_at,
                features=dict(features),
                forward_revenue_365d=Decimal(str(revenue)),
            )
            for snapshot_id, customer_id, fsv, computed_at, features, revenue in (
                self._session.execute(stmt)
            )
        ]


class SqlClvPredictionRepository(OrgScopedRepository[ClvPrediction]):
    def __init__(self, session: Session) -> None:
        super().__init__(session, ClvPrediction)

    def add(self, prediction: ClvPrediction) -> None:
        self._session.add(prediction)

    def latest_for_customer(self, org_id: UUID, customer_id: UUID) -> ClvPrediction | None:
        return self._session.execute(
            self._scoped(org_id)
            .where(ClvPrediction.customer_id == customer_id)
            .order_by(ClvPrediction.predicted_at.desc(), ClvPrediction.id.desc())
            .limit(1)
        ).scalar_one_or_none()

    def latest_per_customer(self, org_id: UUID) -> list[ClvPrediction]:
        # DISTINCT ON keeps each customer's most recent prediction in one pass.
        stmt = (
            self._scoped(org_id)
            .distinct(ClvPrediction.customer_id)
            .order_by(
                ClvPrediction.customer_id,
                ClvPrediction.predicted_at.desc(),
                ClvPrediction.id.desc(),
            )
        )
        return list(self._session.execute(stmt).scalars().all())

    def top_by_retention_value(self, org_id: UUID, limit: int) -> list[ClvPrediction]:
        # Ranking the (already small) per-customer latest set in Python avoids
        # a second DISTINCT-ON-then-ORDER-BY subquery for a value the caller
        # only ever wants top-N of.
        latest = self.latest_per_customer(org_id)
        latest.sort(key=lambda p: p.retention_value, reverse=True)
        return latest[:limit]
