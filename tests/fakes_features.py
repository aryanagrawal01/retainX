"""In-memory fakes for the M4 feature-engineering repositories."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from retainx.domain.entities import FeatureSnapshot
from retainx.domain.read_models import FeatureInputs


class InMemoryFeatureSourceRepository:
    """Returns a preset list of inputs and records the as-of it was asked for."""

    def __init__(self, inputs: list[FeatureInputs] | None = None) -> None:
        self.inputs = inputs or []
        self.calls: list[tuple[UUID, datetime]] = []

    def load_inputs(self, org_id: UUID, as_of: datetime) -> list[FeatureInputs]:
        self.calls.append((org_id, as_of))
        return list(self.inputs)


class InMemoryFeatureSnapshotRepository:
    def __init__(self) -> None:
        self.rows: list[FeatureSnapshot] = []

    def add(self, snapshot: FeatureSnapshot) -> None:
        self.rows.append(snapshot)

    def latest_for_customer(self, org_id: UUID, customer_id: UUID) -> FeatureSnapshot | None:
        matches = [s for s in self.rows if s.org_id == org_id and s.customer_id == customer_id]
        matches.sort(key=lambda s: s.computed_at)
        return matches[-1] if matches else None

    def latest_computed_at(self, org_id: UUID) -> datetime | None:
        moments = [s.computed_at for s in self.rows if s.org_id == org_id]
        return max(moments) if moments else None

    def latest_per_customer(self, org_id: UUID) -> list[tuple[UUID, dict[str, Any]]]:
        return [(s.customer_id, dict(s.features)) for s in self.latest_full_per_customer(org_id)]

    def latest_full_per_customer(self, org_id: UUID) -> list[FeatureSnapshot]:
        latest: dict[UUID, FeatureSnapshot] = {}
        for snapshot in self.rows:
            if snapshot.org_id != org_id:
                continue
            current = latest.get(snapshot.customer_id)
            if current is None or snapshot.computed_at >= current.computed_at:
                latest[snapshot.customer_id] = snapshot
        return list(latest.values())
