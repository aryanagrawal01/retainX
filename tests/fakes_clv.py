"""In-memory fakes for the M9 CLV repositories."""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID

from retainx.domain.entities import ClvPrediction
from retainx.domain.read_models import ClvTrainingSnapshotRow
from tests.fakes_features import InMemoryFeatureSnapshotRepository

_FORWARD_WINDOW_DAYS = 365


class InMemoryClvTrainingDataRepository:
    """Assembles CLV training rows from snapshots plus directly-seeded revenue
    events — mirrors the SQL repository's forward-365-day revenue sum without
    routing through the full event-import fakes."""

    def __init__(self, snapshots: InMemoryFeatureSnapshotRepository) -> None:
        self._snapshots = snapshots
        # (org_id, customer_id, occurred_at, amount) revenue-positive events.
        self.revenue_events: list[tuple[UUID, UUID, datetime, Decimal]] = []

    def add_revenue_event(
        self, org_id: UUID, customer_id: UUID, occurred_at: datetime, amount: Decimal
    ) -> None:
        self.revenue_events.append((org_id, customer_id, occurred_at, amount))

    def load_training_rows(
        self, org_id: UUID, feature_set_version: str
    ) -> list[ClvTrainingSnapshotRow]:
        rows: list[ClvTrainingSnapshotRow] = []
        for snapshot in self._snapshots.rows:
            if snapshot.org_id != org_id or snapshot.feature_set_version != feature_set_version:
                continue
            window_start = snapshot.computed_at
            window_end = snapshot.computed_at + timedelta(days=_FORWARD_WINDOW_DAYS)
            revenue = sum(
                (
                    amount
                    for oid, cid, occurred_at, amount in self.revenue_events
                    if oid == org_id
                    and cid == snapshot.customer_id
                    and window_start < occurred_at <= window_end
                ),
                Decimal("0"),
            )
            rows.append(
                ClvTrainingSnapshotRow(
                    snapshot_id=snapshot.id,
                    customer_id=snapshot.customer_id,
                    feature_set_version=snapshot.feature_set_version,
                    computed_at=snapshot.computed_at,
                    features=dict(snapshot.features),
                    forward_revenue_365d=revenue,
                )
            )
        rows.sort(key=lambda r: (r.computed_at, str(r.snapshot_id)))
        return rows


class InMemoryClvPredictionRepository:
    def __init__(self) -> None:
        self.rows: list[ClvPrediction] = []

    def add(self, prediction: ClvPrediction) -> None:
        self.rows.append(prediction)

    def _for_customer(self, org_id: UUID, customer_id: UUID) -> list[ClvPrediction]:
        matches = [p for p in self.rows if p.org_id == org_id and p.customer_id == customer_id]
        matches.sort(key=lambda p: (p.predicted_at, str(p.id)), reverse=True)
        return matches

    def latest_for_customer(self, org_id: UUID, customer_id: UUID) -> ClvPrediction | None:
        matches = self._for_customer(org_id, customer_id)
        return matches[0] if matches else None

    def latest_per_customer(self, org_id: UUID) -> list[ClvPrediction]:
        latest: dict[UUID, ClvPrediction] = {}
        for prediction in self.rows:
            if prediction.org_id != org_id:
                continue
            current = latest.get(prediction.customer_id)
            if current is None or prediction.predicted_at >= current.predicted_at:
                latest[prediction.customer_id] = prediction
        return list(latest.values())

    def top_by_retention_value(self, org_id: UUID, limit: int) -> list[ClvPrediction]:
        latest = self.latest_per_customer(org_id)
        latest.sort(key=lambda p: p.retention_value, reverse=True)
        return latest[:limit]
