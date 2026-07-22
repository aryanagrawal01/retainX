"""Churn training-data repository: feature snapshots joined with churn outcomes.

Read-only assembly of raw ``TrainingSnapshotRow`` records. The as-of labeling,
censoring, and leakage guard are applied downstream by the pure dataset builder
(``features/churn/training.py``); this repository only performs the org-scoped
JOIN in a single query.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from retainx.domain.entities import Customer, FeatureSnapshot
from retainx.domain.read_models import TrainingSnapshotRow


class SqlTrainingDataRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def load_training_rows(
        self, org_id: UUID, feature_set_version: str
    ) -> list[TrainingSnapshotRow]:
        stmt = (
            select(
                FeatureSnapshot.id,
                FeatureSnapshot.customer_id,
                FeatureSnapshot.feature_set_version,
                FeatureSnapshot.computed_at,
                FeatureSnapshot.features,
                Customer.status,
                Customer.churned_at,
            )
            .join(
                Customer,
                (Customer.id == FeatureSnapshot.customer_id)
                & (Customer.org_id == FeatureSnapshot.org_id),
            )
            .where(
                FeatureSnapshot.org_id == org_id,
                FeatureSnapshot.feature_set_version == feature_set_version,
            )
            .order_by(FeatureSnapshot.computed_at.asc(), FeatureSnapshot.id.asc())
        )
        return [
            TrainingSnapshotRow(
                snapshot_id=snapshot_id,
                customer_id=customer_id,
                feature_set_version=fsv,
                computed_at=computed_at,
                features=dict(features),
                customer_status=status,
                churned_at=churned_at,
            )
            for snapshot_id, customer_id, fsv, computed_at, features, status, churned_at in (
                self._session.execute(stmt)
            )
        ]
