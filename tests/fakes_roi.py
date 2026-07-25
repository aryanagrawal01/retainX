"""In-memory fake for the M12 ROI scenario repository."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from retainx.domain.entities import RoiScenario


class InMemoryRoiScenarioRepository:
    def __init__(self) -> None:
        self.rows: dict[UUID, RoiScenario] = {}

    def add(self, scenario: RoiScenario) -> None:
        # created_at/updated_at are server-side defaults (TimestampMixin);
        # the fakes never flush through a real session, so backfill them
        # here — mirrors InMemoryCampaignRepository._stamp (fakes_campaigns.py).
        now = datetime.now(UTC)
        if scenario.created_at is None:
            scenario.created_at = now
        if scenario.updated_at is None:
            scenario.updated_at = now
        self.rows[scenario.id] = scenario

    def get(self, org_id: UUID, scenario_id: UUID) -> RoiScenario | None:
        scenario = self.rows.get(scenario_id)
        return scenario if scenario is not None and scenario.org_id == org_id else None

    def list_all(self, org_id: UUID) -> list[RoiScenario]:
        items = [s for s in self.rows.values() if s.org_id == org_id]
        items.sort(key=lambda s: (s.created_at, str(s.id)), reverse=True)
        return items
