"""Metrics writer (same-transaction, mirrors ``AuditWriter``) and the admin
System Health read service (ARCHITECTURE.md section 24).

``MetricsWriter.record_in`` is called by other services inside their own
existing transaction, exactly like ``AuditWriter.record_in`` and
``NotificationWriter.emit_in`` — a login, an import finishing, a scoring
run, a Copilot answer/cannot-answer, or a rule block all record their event
atomically with the action that triggered it. The panel itself aggregates
these append-only rows at query time rather than maintaining running
counters, so there is nothing to keep in sync.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from retainx.core.auth_context import AuthContext
from retainx.core.authz import AccessGuard, Permission
from retainx.core.time import Clock
from retainx.domain.entities import MetricEvent
from retainx.domain.interfaces.repositories import MetricEventRepository
from retainx.domain.interfaces.uow import UnitOfWorkFactory
from retainx.features.metrics.names import MetricName
from retainx.features.metrics.schemas import MetricCounterDTO, SystemHealthDTO

MetricEventRepoFactory = Callable[[Session], MetricEventRepository]

_DEFAULT_WINDOW_DAYS = 7


class MetricsWriter:
    def record_in(
        self,
        session: Session,
        repo_factory: MetricEventRepoFactory,
        *,
        org_id: UUID,
        metric: MetricName,
        value: Decimal = Decimal("1"),
        now: datetime,
    ) -> None:
        repo_factory(session).add(
            MetricEvent(
                id=uuid4(),
                org_id=org_id,
                metric_name=metric.value,
                value=value,
                recorded_at=now,
            )
        )


class MetricsService:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        events: MetricEventRepoFactory,
        guard: AccessGuard,
        clock: Clock,
    ) -> None:
        self._uow_factory = uow_factory
        self._events = events
        self._guard = guard
        self._clock = clock

    def get_system_health(
        self, ctx: AuthContext, window_days: int = _DEFAULT_WINDOW_DAYS
    ) -> SystemHealthDTO:
        self._guard.require(ctx, Permission.SYSTEM_HEALTH_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            since = self._clock.now() - timedelta(days=window_days)
            summary = self._events(uow.session).summary_since(ctx.org_id, since)
            counters = tuple(
                MetricCounterDTO(
                    metric_name=name,
                    count=count,
                    total=total,
                    average=(total / count) if count else None,
                )
                for name, (count, total) in sorted(summary.items())
            )
            return SystemHealthDTO(window_days=window_days, counters=counters)
