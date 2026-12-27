"""Feature source & snapshot repositories against real PostgreSQL.

Exercises the SQL as-of filtering and per-customer grouping that the fake-based
unit tests cannot cover.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from retainx.app.container import Container
from retainx.app.facade import AppFacade
from retainx.domain.entities import FeatureSnapshot
from retainx.domain.enums import TransactionType
from retainx.domain.read_models import CustomerUpsert, TransactionInsert, UsageEventInsert
from retainx.features.auth.schemas import RegisterOrgRequest
from retainx.infrastructure.repositories import (
    SqlCustomerRepository,
    SqlEventRepository,
    SqlFeatureSnapshotRepository,
    SqlFeatureSourceRepository,
)
from tests.factories import KNOWN_PASSWORD, unique_email, unique_org_name

pytestmark = pytest.mark.integration

NOW = datetime(2026, 7, 20, 12, 0, tzinfo=UTC)


@pytest.fixture()
def org_id(app_facade: AppFacade) -> UUID:
    result = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("feat"),
            password=KNOWN_PASSWORD,
            full_name="Feature Admin",
        )
    )
    return result.organization.id


def _seed_customer_with_events(container: Container, org_id: UUID) -> UUID:
    with container.unit_of_work() as uow:
        uow.bind_org(org_id)
        customers = SqlCustomerRepository(uow.session)
        customers.upsert_batch(
            org_id,
            [
                CustomerUpsert(
                    external_customer_id="C1", name="Acme", mrr=Decimal("100"), plan="pro"
                )
            ],
        )
        # Sessions are autoflush=False; flush so the id-map SELECT sees the new
        # customer within this transaction (in production, customers are
        # imported and committed before an events import runs).
        uow.session.flush()
        id_map = customers.id_map_for_external_ids(org_id, ["C1"])
        events = SqlEventRepository(uow.session)
        events.insert_transactions(
            org_id,
            id_map,
            [
                TransactionInsert(
                    "C1", NOW - timedelta(days=10), Decimal("200"), TransactionType.PURCHASE
                ),
                # After the cutoff -> must be excluded by the as-of filter.
                TransactionInsert(
                    "C1", NOW + timedelta(days=1), Decimal("999"), TransactionType.PURCHASE
                ),
            ],
        )
        events.insert_usage_events(
            org_id, id_map, [UsageEventInsert("C1", NOW - timedelta(days=2), "login")]
        )
        uow.commit()
        return id_map["C1"]


def test_load_inputs_groups_events_and_applies_as_of(
    app_container: Container, org_id: UUID
) -> None:
    customer_id = _seed_customer_with_events(app_container, org_id)
    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        inputs = SqlFeatureSourceRepository(uow.session).load_inputs(org_id, NOW)

    assert len(inputs) == 1
    row = inputs[0]
    assert row.customer_id == customer_id
    assert row.plan == "pro"
    # The future transaction is filtered out; only the 10-days-ago one remains.
    assert len(row.transactions) == 1
    assert row.transactions[0].amount == Decimal("200")
    assert len(row.usage) == 1
    assert row.usage[0].event_type == "login"


def test_load_inputs_earlier_cutoff_excludes_recent_events(
    app_container: Container, org_id: UUID
) -> None:
    _seed_customer_with_events(app_container, org_id)
    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        # As of 30 days ago, the 10-days-ago transaction hasn't happened yet.
        inputs = SqlFeatureSourceRepository(uow.session).load_inputs(
            org_id, NOW - timedelta(days=30)
        )
    assert len(inputs) == 1
    assert inputs[0].transactions == ()


class TestSnapshotRepository:
    def test_add_and_latest_for_customer(self, app_container: Container, org_id: UUID) -> None:
        customer_id = uuid4()
        with app_container.unit_of_work() as uow:
            uow.bind_org(org_id)
            repo = SqlFeatureSnapshotRepository(uow.session)
            repo.add(
                FeatureSnapshot(
                    id=uuid4(),
                    org_id=org_id,
                    customer_id=customer_id,
                    feature_set_version="fs_v1",
                    computed_at=NOW - timedelta(days=1),
                    features={"mrr": 10.0},
                )
            )
            repo.add(
                FeatureSnapshot(
                    id=uuid4(),
                    org_id=org_id,
                    customer_id=customer_id,
                    feature_set_version="fs_v1",
                    computed_at=NOW,
                    features={"mrr": 20.0},
                )
            )
            uow.commit()

        with app_container.unit_of_work() as uow:
            uow.bind_org(org_id)
            repo = SqlFeatureSnapshotRepository(uow.session)
            latest = repo.latest_for_customer(org_id, customer_id)
            assert latest is not None
            assert latest.features["mrr"] == 20.0  # most recent run
            assert repo.latest_computed_at(org_id) == NOW

    def test_latest_for_unknown_customer_is_none(
        self, app_container: Container, org_id: UUID
    ) -> None:
        with app_container.unit_of_work() as uow:
            uow.bind_org(org_id)
            repo = SqlFeatureSnapshotRepository(uow.session)
            assert repo.latest_for_customer(org_id, uuid4()) is None
            assert repo.latest_computed_at(org_id) is None
