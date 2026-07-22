"""Training-data JOIN repository against real PostgreSQL.

Verifies the feature-snapshot ⋈ customer-outcome assembly the pure dataset
builder consumes: churn outcome attached, feature-set filtered, time-ordered.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from retainx.app.container import Container
from retainx.app.facade import AppFacade
from retainx.domain.entities import FeatureSnapshot
from retainx.domain.enums import CustomerStatus
from retainx.domain.read_models import CustomerUpsert
from retainx.features.auth.schemas import RegisterOrgRequest
from retainx.infrastructure.repositories import (
    SqlCustomerRepository,
    SqlFeatureSnapshotRepository,
    SqlTrainingDataRepository,
)
from tests.factories import KNOWN_PASSWORD, unique_email, unique_org_name

pytestmark = pytest.mark.integration

NOW = datetime(2026, 7, 20, 12, 0, tzinfo=UTC)


@pytest.fixture()
def org_id(app_facade: AppFacade) -> UUID:
    result = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("traindata"),
            password=KNOWN_PASSWORD,
            full_name="Train Data Admin",
        )
    )
    return result.organization.id


def _seed(container: Container, org_id: UUID) -> None:
    with container.unit_of_work() as uow:
        uow.bind_org(org_id)
        customers = SqlCustomerRepository(uow.session)
        customers.upsert_batch(
            org_id,
            [
                CustomerUpsert(
                    external_customer_id="CHURNED",
                    name="Gone",
                    mrr=Decimal("100"),
                    status=CustomerStatus.CHURNED,
                    churned_at=date(2026, 3, 1),
                ),
                CustomerUpsert(external_customer_id="ACTIVE", name="Here", mrr=Decimal("100")),
            ],
        )
        uow.session.flush()
        id_map = customers.id_map_for_external_ids(org_id, ["CHURNED", "ACTIVE"])
        snapshots = SqlFeatureSnapshotRepository(uow.session)
        # Two fs_v1 snapshots at different times, plus one of another version.
        snapshots.add(
            FeatureSnapshot(
                id=uuid4(),
                org_id=org_id,
                customer_id=id_map["ACTIVE"],
                feature_set_version="fs_v1",
                computed_at=NOW - timedelta(days=10),
                features={"mrr": 100.0},
            )
        )
        snapshots.add(
            FeatureSnapshot(
                id=uuid4(),
                org_id=org_id,
                customer_id=id_map["CHURNED"],
                feature_set_version="fs_v1",
                computed_at=NOW - timedelta(days=5),
                features={"mrr": 100.0},
            )
        )
        snapshots.add(
            FeatureSnapshot(
                id=uuid4(),
                org_id=org_id,
                customer_id=id_map["ACTIVE"],
                feature_set_version="fs_v2",
                computed_at=NOW - timedelta(days=1),
                features={"mrr": 100.0},
            )
        )
        uow.commit()


def test_load_training_rows_joins_outcome_and_filters_version(
    app_container: Container, org_id: UUID
) -> None:
    _seed(app_container, org_id)
    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        rows = SqlTrainingDataRepository(uow.session).load_training_rows(org_id, "fs_v1")

    # Only the two fs_v1 snapshots; the fs_v2 one is filtered out.
    assert len(rows) == 2
    # Ordered by computed_at ascending.
    assert rows[0].computed_at < rows[1].computed_at
    outcomes = {r.customer_status: r.churned_at for r in rows}
    assert outcomes[CustomerStatus.CHURNED] == date(2026, 3, 1)
    assert outcomes[CustomerStatus.ACTIVE] is None


def test_load_training_rows_empty_when_no_snapshots(app_container: Container, org_id: UUID) -> None:
    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        assert SqlTrainingDataRepository(uow.session).load_training_rows(org_id, "fs_v1") == []
