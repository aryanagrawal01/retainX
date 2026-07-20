"""Customer & import repository tests against real PostgreSQL (with RLS active).

Every operation runs inside a unit of work bound to the org, because the
business tables enforce ``FORCE ROW LEVEL SECURITY`` and queries without the
``app.current_org`` GUC set see nothing (tested in test_rls.py).
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

import pytest

from retainx.app.container import Container
from retainx.app.facade import AppFacade
from retainx.core.pagination import PageRequest
from retainx.domain.enums import CustomerStatus, TransactionType
from retainx.domain.read_models import (
    CustomerFilter,
    CustomerUpsert,
    TransactionInsert,
)
from retainx.features.auth.schemas import RegisterOrgRequest
from retainx.infrastructure.repositories import (
    SqlCustomerRepository,
    SqlEventRepository,
)
from tests.factories import KNOWN_PASSWORD, unique_email, unique_org_name

pytestmark = pytest.mark.integration


@pytest.fixture()
def org_id(app_facade: AppFacade) -> UUID:
    result = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("repo"),
            password=KNOWN_PASSWORD,
            full_name="Repo Admin",
        )
    )
    return result.organization.id


def _upsert(ext: str, name: str, **kwargs: object) -> CustomerUpsert:
    return CustomerUpsert(
        external_customer_id=ext,
        name=name,
        mrr=kwargs.pop("mrr", Decimal("100")),  # type: ignore[arg-type]
        **kwargs,  # type: ignore[arg-type]
    )


class TestUpsert:
    def test_insert_then_read_back(self, app_container: Container, org_id: UUID) -> None:
        with app_container.unit_of_work() as uow:
            uow.bind_org(org_id)
            result = SqlCustomerRepository(uow.session).upsert_batch(
                org_id, [_upsert("C1", "Acme", region="EMEA")]
            )
            uow.commit()
        assert result.inserted == 1
        assert result.updated == 0

        # Assert while the session is alive (services likewise map entities to
        # DTOs inside the unit of work); a detached entity would expire on exit.
        with app_container.unit_of_work() as uow:
            uow.bind_org(org_id)
            customer = SqlCustomerRepository(uow.session).get_by_external_id(org_id, "C1")
            assert customer is not None
            assert customer.name == "Acme"
            assert customer.region == "EMEA"
            assert customer.status is CustomerStatus.ACTIVE

    def test_reimport_updates_and_merges_attributes(
        self, app_container: Container, org_id: UUID
    ) -> None:
        with app_container.unit_of_work() as uow:
            uow.bind_org(org_id)
            SqlCustomerRepository(uow.session).upsert_batch(
                org_id, [_upsert("C1", "Acme", attributes={"tier": "gold"})]
            )
            uow.commit()
        with app_container.unit_of_work() as uow:
            uow.bind_org(org_id)
            result = SqlCustomerRepository(uow.session).upsert_batch(
                org_id,
                [_upsert("C1", "Acme Renamed", mrr=Decimal("250"), attributes={"seg": "ent"})],
            )
            uow.commit()
        assert result.updated == 1

        with app_container.unit_of_work() as uow:
            uow.bind_org(org_id)
            customer = SqlCustomerRepository(uow.session).get_by_external_id(org_id, "C1")
            assert customer is not None
            assert customer.name == "Acme Renamed"
            assert customer.mrr == Decimal("250")
            assert customer.attributes == {"tier": "gold", "seg": "ent"}  # merged


class TestSearchAndCount:
    def _seed(self, app_container: Container, org_id: UUID) -> None:
        with app_container.unit_of_work() as uow:
            uow.bind_org(org_id)
            SqlCustomerRepository(uow.session).upsert_batch(
                org_id,
                [
                    _upsert("C1", "Acme", region="EMEA", status=CustomerStatus.ACTIVE),
                    _upsert("C2", "Globex", region="APAC", status=CustomerStatus.CHURNED),
                    _upsert("C3", "Initech", region="EMEA", status=CustomerStatus.ACTIVE),
                ],
            )
            uow.commit()

    def test_count_by_status(self, app_container: Container, org_id: UUID) -> None:
        self._seed(app_container, org_id)
        with app_container.unit_of_work() as uow:
            uow.bind_org(org_id)
            counts = SqlCustomerRepository(uow.session).count_by_status(org_id)
        assert counts["active"] == 2
        assert counts["churned"] == 1

    def test_search_by_query_and_status(self, app_container: Container, org_id: UUID) -> None:
        self._seed(app_container, org_id)
        with app_container.unit_of_work() as uow:
            uow.bind_org(org_id)
            repo = SqlCustomerRepository(uow.session)
            by_name = repo.search(org_id, CustomerFilter(query="glob"), PageRequest())
            by_status = repo.search(
                org_id, CustomerFilter(status=CustomerStatus.ACTIVE), PageRequest()
            )
            by_region = repo.search(org_id, CustomerFilter(region="EMEA"), PageRequest())
            assert by_name.total == 1
            assert by_name.items[0].external_customer_id == "C2"
            assert by_status.total == 2
            assert by_region.total == 2

    def test_pagination(self, app_container: Container, org_id: UUID) -> None:
        self._seed(app_container, org_id)
        with app_container.unit_of_work() as uow:
            uow.bind_org(org_id)
            page1 = SqlCustomerRepository(uow.session).search(
                org_id, CustomerFilter(), PageRequest(page=1, page_size=2)
            )
        assert page1.total == 3
        assert len(page1.items) == 2
        assert page1.has_next


class TestEventsAndIdMap:
    def test_id_map_and_transaction_insert(self, app_container: Container, org_id: UUID) -> None:
        with app_container.unit_of_work() as uow:
            uow.bind_org(org_id)
            SqlCustomerRepository(uow.session).upsert_batch(org_id, [_upsert("C1", "Acme")])
            uow.commit()

        with app_container.unit_of_work() as uow:
            uow.bind_org(org_id)
            customers = SqlCustomerRepository(uow.session)
            id_map = customers.id_map_for_external_ids(org_id, ["C1", "C9"])
            assert set(id_map) == {"C1"}  # C9 does not exist

            events = SqlEventRepository(uow.session)
            result = events.insert_transactions(
                org_id,
                id_map,
                [
                    TransactionInsert(
                        external_customer_id="C1",
                        occurred_at=datetime(2026, 7, 20, tzinfo=UTC),
                        amount=Decimal("50"),
                        type=TransactionType.PURCHASE,
                    ),
                    TransactionInsert(
                        external_customer_id="C9",  # unmatched -> skipped
                        occurred_at=datetime(2026, 7, 20, tzinfo=UTC),
                        amount=Decimal("10"),
                        type=TransactionType.PURCHASE,
                    ),
                ],
            )
            uow.commit()
        assert result.inserted == 1
        assert result.unmatched_external_ids == ("C9",)
