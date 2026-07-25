"""In-memory fakes for the M15 notification, report, and metric-event
repositories."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from retainx.core.pagination import Page, PageRequest
from retainx.domain.entities import MetricEvent, Notification, Report


def _stamp(entity: Notification | Report) -> None:
    # created_at/updated_at are server-side defaults (TimestampMixin); the
    # fakes never flush through a real session, so backfill them here —
    # mirrors InMemoryCampaignRepository._stamp (fakes_campaigns.py).
    now = datetime.now(UTC)
    if entity.created_at is None:
        entity.created_at = now
    if entity.updated_at is None:
        entity.updated_at = now


class InMemoryNotificationRepository:
    def __init__(self) -> None:
        self.rows: list[Notification] = []

    def add(self, notification: Notification) -> None:
        _stamp(notification)
        self.rows.append(notification)

    def list_for_user(
        self, org_id: UUID, user_id: UUID, page: PageRequest, *, unread_only: bool = False
    ) -> Page[Notification]:
        items = [n for n in self.rows if n.org_id == org_id and n.user_id == user_id]
        if unread_only:
            items = [n for n in items if n.read_at is None]
        items.sort(key=lambda n: (n.created_at, str(n.id)), reverse=True)
        window = items[page.offset : page.offset + page.page_size]
        return Page.build(items=window, total=len(items), request=page)

    def mark_read(
        self, org_id: UUID, user_id: UUID, notification_ids: Sequence[UUID], now: datetime
    ) -> int:
        ids = set(notification_ids)
        count = 0
        for n in self.rows:
            if n.org_id == org_id and n.user_id == user_id and n.id in ids and n.read_at is None:
                n.read_at = now
                count += 1
        return count

    def unread_count(self, org_id: UUID, user_id: UUID) -> int:
        return sum(
            1
            for n in self.rows
            if n.org_id == org_id and n.user_id == user_id and n.read_at is None
        )


class InMemoryReportRepository:
    def __init__(self) -> None:
        self.rows: dict[UUID, Report] = {}

    def add(self, report: Report) -> None:
        _stamp(report)
        self.rows[report.id] = report

    def get(self, org_id: UUID, report_id: UUID) -> Report | None:
        report = self.rows.get(report_id)
        return report if report is not None and report.org_id == org_id else None

    def list_page(self, org_id: UUID, page: PageRequest) -> Page[Report]:
        items = [r for r in self.rows.values() if r.org_id == org_id]
        items.sort(key=lambda r: (r.created_at, str(r.id)), reverse=True)
        window = items[page.offset : page.offset + page.page_size]
        return Page.build(items=window, total=len(items), request=page)


class InMemoryMetricEventRepository:
    def __init__(self) -> None:
        self.rows: list[MetricEvent] = []

    def add(self, event: MetricEvent) -> None:
        self.rows.append(event)

    def summary_since(self, org_id: UUID, since: datetime) -> dict[str, tuple[int, float]]:
        totals: dict[str, tuple[int, Decimal]] = {}
        for event in self.rows:
            if event.org_id != org_id or event.recorded_at < since:
                continue
            count, total = totals.get(event.metric_name, (0, Decimal("0")))
            totals[event.metric_name] = (count + 1, total + event.value)
        return {name: (count, float(total)) for name, (count, total) in totals.items()}
