"""In-memory fakes for the M5 health and settings repositories."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from uuid import UUID

from retainx.domain.entities import HealthScore, OrgSettings


class InMemoryHealthScoreRepository:
    def __init__(self) -> None:
        self.rows: list[HealthScore] = []

    def add(self, score: HealthScore) -> None:
        self.rows.append(score)

    def _for(self, org_id: UUID, customer_id: UUID) -> list[HealthScore]:
        matches = [s for s in self.rows if s.org_id == org_id and s.customer_id == customer_id]
        matches.sort(key=lambda s: s.computed_at)
        return matches

    def latest_for_customer(self, org_id: UUID, customer_id: UUID) -> HealthScore | None:
        matches = self._for(org_id, customer_id)
        return matches[-1] if matches else None

    def history_for_customer(
        self, org_id: UUID, customer_id: UUID, limit: int
    ) -> list[HealthScore]:
        return list(reversed(self._for(org_id, customer_id)))[:limit]

    def band_distribution(self, org_id: UUID) -> Mapping[str, int]:
        latest: dict[UUID, HealthScore] = {}
        for score in self.rows:
            if score.org_id != org_id:
                continue
            current = latest.get(score.customer_id)
            if current is None or score.computed_at >= current.computed_at:
                latest[score.customer_id] = score
        counts: dict[str, int] = {}
        for score in latest.values():
            counts[score.band.value] = counts.get(score.band.value, 0) + 1
        return counts

    def latest_computed_at(self, org_id: UUID) -> datetime | None:
        moments = [s.computed_at for s in self.rows if s.org_id == org_id]
        return max(moments) if moments else None


class InMemoryOrgSettingsRepository:
    def __init__(self) -> None:
        self.rows: dict[UUID, OrgSettings] = {}

    def add(self, settings: OrgSettings) -> None:
        self.rows[settings.org_id] = settings

    def get(self, org_id: UUID) -> OrgSettings | None:
        return self.rows.get(org_id)
