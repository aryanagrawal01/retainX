"""Revenue-at-risk snapshot repository against real PostgreSQL: append-only
trend history and tenant scoping.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from retainx.app.container import Container
from retainx.app.facade import AppFacade
from retainx.domain.entities import RevenueRiskSnapshot
from retainx.features.auth.schemas import RegisterOrgRequest
from retainx.infrastructure.repositories import SqlRevenueRiskSnapshotRepository
from tests.factories import KNOWN_PASSWORD, unique_email, unique_org_name

pytestmark = pytest.mark.integration

NOW = datetime(2026, 7, 20, 12, 0, tzinfo=UTC)


@pytest.fixture()
def org_id(app_facade: AppFacade) -> UUID:
    result = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("riskrepo"),
            password=KNOWN_PASSWORD,
            full_name="Risk Repo Admin",
        )
    )
    return result.organization.id


def _snapshot(org_id: UUID, *, mrr_at_risk: str, computed_at: datetime) -> RevenueRiskSnapshot:
    return RevenueRiskSnapshot(
        id=uuid4(),
        org_id=org_id,
        computed_at=computed_at,
        mrr_at_risk=Decimal(mrr_at_risk),
        arr_at_risk=Decimal(mrr_at_risk) * 12,
        breakdown={"region": {"US": float(mrr_at_risk)}, "product": {}, "segment": {}, "band": {}},
    )


def test_latest_and_trend_are_ordered(app_container: Container, org_id: UUID) -> None:
    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        repo = SqlRevenueRiskSnapshotRepository(uow.session)
        repo.add(_snapshot(org_id, mrr_at_risk="100.00", computed_at=NOW - timedelta(days=2)))
        repo.add(_snapshot(org_id, mrr_at_risk="150.00", computed_at=NOW - timedelta(days=1)))
        repo.add(_snapshot(org_id, mrr_at_risk="200.00", computed_at=NOW))
        uow.commit()

    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        repo = SqlRevenueRiskSnapshotRepository(uow.session)
        latest = repo.latest(org_id)
        assert latest is not None
        assert latest.mrr_at_risk == Decimal("200.00")
        assert latest.breakdown["region"]["US"] == 200.0
        trend_values = [
            float(s.mrr_at_risk)
            for s in repo.trend(org_id, since=NOW - timedelta(days=1, hours=12))
        ]

    assert trend_values == [150.0, 200.0]  # oldest first, in window


def test_revenue_risk_snapshots_are_tenant_scoped(
    app_facade: AppFacade, app_container: Container
) -> None:
    org_a = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("riska"),
            password=KNOWN_PASSWORD,
            full_name="A",
        )
    ).organization.id
    org_b = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("riskb"),
            password=KNOWN_PASSWORD,
            full_name="B",
        )
    ).organization.id
    with app_container.unit_of_work() as uow:
        uow.bind_org(org_a)
        SqlRevenueRiskSnapshotRepository(uow.session).add(
            _snapshot(org_a, mrr_at_risk="500.00", computed_at=NOW)
        )
        uow.commit()

    with app_container.unit_of_work() as uow:
        uow.bind_org(org_b)
        repo = SqlRevenueRiskSnapshotRepository(uow.session)
        assert repo.latest(org_b) is None
        assert repo.trend(org_b, since=NOW - timedelta(days=30)) == []
