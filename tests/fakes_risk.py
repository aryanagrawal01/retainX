"""In-memory fake for the M9 revenue-at-risk snapshot repository."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from retainx.domain.entities import RevenueRiskSnapshot


class InMemoryRevenueRiskSnapshotRepository:
    def __init__(self) -> None:
        self.rows: list[RevenueRiskSnapshot] = []

    def add(self, snapshot: RevenueRiskSnapshot) -> None:
        self.rows.append(snapshot)

    def latest(self, org_id: UUID) -> RevenueRiskSnapshot | None:
        matches = [s for s in self.rows if s.org_id == org_id]
        matches.sort(key=lambda s: (s.computed_at, str(s.id)))
        return matches[-1] if matches else None

    def trend(self, org_id: UUID, since: datetime) -> list[RevenueRiskSnapshot]:
        matches = [s for s in self.rows if s.org_id == org_id and s.computed_at >= since]
        matches.sort(key=lambda s: s.computed_at)
        return matches
