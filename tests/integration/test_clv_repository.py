"""CLV repositories against real PostgreSQL: the forward-365-day revenue
correlated subquery, append-only prediction history, and tenant scoping.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from retainx.app.container import Container
from retainx.app.facade import AppFacade
from retainx.domain.entities import ClvPrediction, FeatureSnapshot, Transaction
from retainx.domain.enums import TransactionType
from retainx.domain.read_models import CustomerUpsert
from retainx.features.auth.schemas import RegisterOrgRequest
from retainx.infrastructure.repositories import (
    SqlClvPredictionRepository,
    SqlClvTrainingDataRepository,
    SqlCustomerRepository,
    SqlFeatureSnapshotRepository,
)
from tests.factories import KNOWN_PASSWORD, unique_email, unique_org_name

pytestmark = pytest.mark.integration

NOW = datetime(2026, 7, 20, 12, 0, tzinfo=UTC)


@pytest.fixture()
def org_id(app_facade: AppFacade) -> UUID:
    result = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("clvrepo"),
            password=KNOWN_PASSWORD,
            full_name="CLV Repo Admin",
        )
    )
    return result.organization.id


def _seed_customer(container: Container, org_id: UUID, external_id: str) -> UUID:
    with container.unit_of_work() as uow:
        uow.bind_org(org_id)
        SqlCustomerRepository(uow.session).upsert_batch(
            org_id,
            [CustomerUpsert(external_customer_id=external_id, name="Acme", mrr=Decimal("100"))],
        )
        uow.session.flush()  # sessions are not autoflushed (session.py); the
        # subsequent lookup needs the pending insert visible.
        customer = SqlCustomerRepository(uow.session).get_by_external_id(org_id, external_id)
        assert customer is not None
        customer_id = customer.id
        uow.commit()
    return customer_id


def test_forward_revenue_window_is_computed_correctly(
    app_container: Container, org_id: UUID
) -> None:
    customer_id = _seed_customer(app_container, org_id, "C1")
    cutoff = NOW - timedelta(days=400)  # window fully elapsed relative to NOW

    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        SqlFeatureSnapshotRepository(uow.session).add(
            FeatureSnapshot(
                id=uuid4(),
                org_id=org_id,
                customer_id=customer_id,
                feature_set_version="fs_v1",
                computed_at=cutoff,
                features={"mrr": 100.0},
            )
        )
        # Inside the (cutoff, cutoff+365d] window -> counted.
        uow.session.add(
            Transaction(
                id=uuid4(),
                org_id=org_id,
                customer_id=customer_id,
                occurred_at=cutoff + timedelta(days=30),
                amount=Decimal("100.00"),
                type=TransactionType.PURCHASE,
            )
        )
        # Also inside the window, a second revenue-positive transaction.
        uow.session.add(
            Transaction(
                id=uuid4(),
                org_id=org_id,
                customer_id=customer_id,
                occurred_at=cutoff + timedelta(days=200),
                amount=Decimal("50.00"),
                type=TransactionType.RENEWAL,
            )
        )
        # Before the snapshot cutoff -> must not be counted (leakage guard).
        uow.session.add(
            Transaction(
                id=uuid4(),
                org_id=org_id,
                customer_id=customer_id,
                occurred_at=cutoff - timedelta(days=5),
                amount=Decimal("999.00"),
                type=TransactionType.PURCHASE,
            )
        )
        # A non-revenue type inside the window -> must not be counted.
        uow.session.add(
            Transaction(
                id=uuid4(),
                org_id=org_id,
                customer_id=customer_id,
                occurred_at=cutoff + timedelta(days=10),
                amount=Decimal("20.00"),
                type=TransactionType.REFUND,
            )
        )
        uow.commit()

    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        rows = SqlClvTrainingDataRepository(uow.session).load_training_rows(org_id, "fs_v1")

    assert len(rows) == 1
    assert rows[0].forward_revenue_365d == Decimal("150.00")


def _prediction(
    org_id: UUID, customer_id: UUID, *, retention_value: str, predicted_at: datetime
) -> ClvPrediction:
    return ClvPrediction(
        id=uuid4(),
        org_id=org_id,
        customer_id=customer_id,
        model_id=None,
        predicted_at=predicted_at,
        expected_revenue_12m=Decimal("1200.00"),
        expected_revenue_24m=Decimal("2000.00"),
        expected_profit_12m=Decimal("840.00"),
        expected_lifespan_months=Decimal("12.0"),
        retention_value=Decimal(retention_value),
        method="heuristic",
    )


def test_history_and_top_by_retention_value(app_container: Container, org_id: UUID) -> None:
    cust_a = _seed_customer(app_container, org_id, "A")
    cust_b = _seed_customer(app_container, org_id, "B")

    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        repo = SqlClvPredictionRepository(uow.session)
        # cust_a: older low retention_value then a newer, higher one (latest wins).
        repo.add(_prediction(org_id, cust_a, retention_value="50.00", predicted_at=NOW))
        repo.add(
            _prediction(
                org_id, cust_a, retention_value="500.00", predicted_at=NOW + timedelta(days=1)
            )
        )
        repo.add(_prediction(org_id, cust_b, retention_value="300.00", predicted_at=NOW))
        uow.commit()

    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        repo = SqlClvPredictionRepository(uow.session)
        latest_a = repo.latest_for_customer(org_id, cust_a)
        assert latest_a is not None
        latest_a_value = latest_a.retention_value
        latest_count = len(repo.latest_per_customer(org_id))
        top_values = [float(p.retention_value) for p in repo.top_by_retention_value(org_id, 10)]

    assert latest_a_value == Decimal("500.00")
    assert latest_count == 2  # one per customer, not per row
    assert top_values == [500.0, 300.0]  # ranked descending


def test_clv_predictions_are_tenant_scoped(app_facade: AppFacade, app_container: Container) -> None:
    org_a = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("clva"),
            password=KNOWN_PASSWORD,
            full_name="A",
        )
    ).organization.id
    org_b = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("clvb"),
            password=KNOWN_PASSWORD,
            full_name="B",
        )
    ).organization.id
    customer = _seed_customer(app_container, org_a, "C1")
    with app_container.unit_of_work() as uow:
        uow.bind_org(org_a)
        SqlClvPredictionRepository(uow.session).add(
            _prediction(org_a, customer, retention_value="500.00", predicted_at=NOW)
        )
        uow.commit()

    with app_container.unit_of_work() as uow:
        uow.bind_org(org_b)
        repo = SqlClvPredictionRepository(uow.session)
        assert repo.latest_for_customer(org_b, customer) is None
        assert repo.latest_per_customer(org_b) == []
        assert repo.top_by_retention_value(org_b, 10) == []
