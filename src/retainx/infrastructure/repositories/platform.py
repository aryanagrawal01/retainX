"""Notification, report, and metric-event repositories (M15)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from retainx.core.pagination import Page, PageRequest
from retainx.domain.entities import MetricEvent, Notification, Report
from retainx.infrastructure.repositories.base import OrgScopedRepository


class SqlNotificationRepository(OrgScopedRepository[Notification]):
    def __init__(self, session: Session) -> None:
        super().__init__(session, Notification)

    def add(self, notification: Notification) -> None:
        self._session.add(notification)

    def list_for_user(
        self, org_id: UUID, user_id: UUID, page: PageRequest, *, unread_only: bool = False
    ) -> Page[Notification]:
        stmt = self._scoped(org_id).where(Notification.user_id == user_id)
        if unread_only:
            stmt = stmt.where(Notification.read_at.is_(None))
        stmt = stmt.order_by(Notification.created_at.desc(), Notification.id.desc())
        return self._paginate(stmt, page)

    def mark_read(
        self, org_id: UUID, user_id: UUID, notification_ids: Sequence[UUID], now: datetime
    ) -> int:
        if not notification_ids:
            return 0
        rows = (
            self._session.execute(
                self._scoped(org_id).where(
                    Notification.user_id == user_id,
                    Notification.id.in_(notification_ids),
                    Notification.read_at.is_(None),
                )
            )
            .scalars()
            .all()
        )
        for row in rows:
            row.read_at = now
        return len(rows)

    def unread_count(self, org_id: UUID, user_id: UUID) -> int:
        return self._session.execute(
            select(func.count()).select_from(
                self._scoped(org_id)
                .where(Notification.user_id == user_id, Notification.read_at.is_(None))
                .subquery()
            )
        ).scalar_one()


class SqlReportRepository(OrgScopedRepository[Report]):
    def __init__(self, session: Session) -> None:
        super().__init__(session, Report)

    def add(self, report: Report) -> None:
        self._session.add(report)

    def get(self, org_id: UUID, report_id: UUID) -> Report | None:
        return self._session.execute(
            self._scoped(org_id).where(Report.id == report_id)
        ).scalar_one_or_none()

    def list_page(self, org_id: UUID, page: PageRequest) -> Page[Report]:
        stmt = self._scoped(org_id).order_by(Report.created_at.desc(), Report.id.desc())
        return self._paginate(stmt, page)


class SqlMetricEventRepository(OrgScopedRepository[MetricEvent]):
    def __init__(self, session: Session) -> None:
        super().__init__(session, MetricEvent)

    def add(self, event: MetricEvent) -> None:
        self._session.add(event)

    def summary_since(self, org_id: UUID, since: datetime) -> dict[str, tuple[int, float]]:
        rows = self._session.execute(
            select(MetricEvent.metric_name, func.count(), func.sum(MetricEvent.value))
            .where(MetricEvent.org_id == org_id, MetricEvent.recorded_at >= since)
            .group_by(MetricEvent.metric_name)
        ).all()
        return {
            name: (count, float(total if total is not None else Decimal("0")))
            for name, count, total in rows
        }
