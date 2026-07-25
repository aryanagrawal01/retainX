"""In-memory fake for the M13 customer-timeline read repository."""

from __future__ import annotations

from uuid import UUID

from retainx.domain.read_models import TimelineEntry


class InMemoryCustomerTimelineRepository:
    def __init__(self) -> None:
        self.rows: dict[UUID, list[TimelineEntry]] = {}

    def add(self, customer_id: UUID, entry: TimelineEntry) -> None:
        self.rows.setdefault(customer_id, []).append(entry)

    def list_for_customer(
        self, org_id: UUID, customer_id: UUID, limit: int = 50
    ) -> list[TimelineEntry]:
        entries = sorted(self.rows.get(customer_id, []), key=lambda e: e.occurred_at, reverse=True)
        return entries[:limit]
