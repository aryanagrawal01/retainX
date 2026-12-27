"""MetricsService: System Health panel aggregation and admin-only RBAC
(ARCHITECTURE.md section 24)."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest

from retainx.core.exceptions import PermissionDeniedError
from retainx.domain.enums import Role
from retainx.features.metrics.names import MetricName
from tests.harness import Harness


@pytest.fixture()
def harness() -> Harness:
    return Harness()


def _record(
    harness: Harness, org_id, metric: MetricName, value: str, *, days_ago: int = 0
):  # noqa: ANN001
    with harness.uow_factory() as uow:
        harness.metrics_writer.record_in(
            uow.session,
            lambda _s: harness.metric_events,
            org_id=org_id,
            metric=metric,
            value=Decimal(value),
            now=harness.clock.now() - timedelta(days=days_ago),
        )
        uow.commit()


class TestSystemHealth:
    def test_aggregates_count_and_total_per_metric(self, harness: Harness) -> None:
        org = harness.seed_org()
        ctx = harness.ctx_for(harness.seed_member(org, role=Role.ADMIN))
        _record(harness, org.id, MetricName.SCORING_RUN, "10")
        _record(harness, org.id, MetricName.SCORING_RUN, "20")
        _record(harness, org.id, MetricName.LOGIN, "1")

        health = harness.metrics_service.get_system_health(ctx)

        by_name = {c.metric_name: c for c in health.counters}
        assert by_name["scoring_run"].count == 2
        assert by_name["scoring_run"].total == pytest.approx(30.0)
        assert by_name["scoring_run"].average == pytest.approx(15.0)
        assert by_name["login"].count == 1

    def test_excludes_events_outside_the_window(self, harness: Harness) -> None:
        org = harness.seed_org()
        ctx = harness.ctx_for(harness.seed_member(org, role=Role.ADMIN))
        _record(harness, org.id, MetricName.LOGIN, "1", days_ago=30)

        health = harness.metrics_service.get_system_health(ctx, window_days=7)

        assert health.counters == ()

    def test_scopes_to_org(self, harness: Harness) -> None:
        org_a = harness.seed_org()
        org_b = harness.seed_org()
        ctx_a = harness.ctx_for(harness.seed_member(org_a, role=Role.ADMIN))
        _record(harness, org_b.id, MetricName.LOGIN, "1")

        health = harness.metrics_service.get_system_health(ctx_a)

        assert health.counters == ()


class TestGuards:
    def test_only_admin_can_view_system_health(self, harness: Harness) -> None:
        org = harness.seed_org()
        for role in Role:
            ctx = harness.ctx_for(harness.seed_member(org, role=role))
            if role is Role.ADMIN:
                harness.metrics_service.get_system_health(ctx)
            else:
                with pytest.raises(PermissionDeniedError):
                    harness.metrics_service.get_system_health(ctx)
