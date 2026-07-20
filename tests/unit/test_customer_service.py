"""CustomerService reads: list, detail, stats, filters, RBAC."""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

import pytest

from retainx.core.exceptions import NotFoundError
from retainx.core.pagination import PageRequest
from retainx.domain.enums import CustomerStatus, Role
from retainx.domain.read_models import CustomerFilter, CustomerUpsert
from tests.harness import Harness


@pytest.fixture()
def harness() -> Harness:
    return Harness()


def _seed(harness: Harness, org_id, rows: list[CustomerUpsert]) -> None:  # noqa: ANN001
    harness.customers.upsert_batch(org_id, rows)


def _upsert(ext: str, name: str, **kwargs) -> CustomerUpsert:  # noqa: ANN003
    return CustomerUpsert(
        external_customer_id=ext, name=name, mrr=kwargs.pop("mrr", Decimal("100")), **kwargs
    )


class TestList:
    def test_list_and_stats(self, harness: Harness) -> None:
        org = harness.seed_org()
        ctx = harness.ctx_for(harness.seed_member(org, role=Role.READONLY))
        _seed(
            harness,
            org.id,
            [
                _upsert("C1", "Acme", status=CustomerStatus.ACTIVE),
                _upsert("C2", "Globex", status=CustomerStatus.CHURNED),
                _upsert("C3", "Initech", status=CustomerStatus.ACTIVE),
            ],
        )
        stats = harness.customer_service.stats(ctx)
        assert stats.total == 3
        assert stats.by_status["active"] == 2
        assert stats.by_status["churned"] == 1

        page = harness.customer_service.list_customers(ctx, CustomerFilter(), PageRequest())
        assert page.total == 3

    def test_filter_by_status(self, harness: Harness) -> None:
        org = harness.seed_org()
        ctx = harness.ctx_for(harness.seed_member(org, role=Role.ANALYST))
        _seed(
            harness,
            org.id,
            [
                _upsert("C1", "Acme", status=CustomerStatus.ACTIVE),
                _upsert("C2", "Globex", status=CustomerStatus.CHURNED),
            ],
        )
        page = harness.customer_service.list_customers(
            ctx, CustomerFilter(status=CustomerStatus.CHURNED), PageRequest()
        )
        assert page.total == 1
        assert page.items[0].name == "Globex"

    def test_search_by_name(self, harness: Harness) -> None:
        org = harness.seed_org()
        ctx = harness.ctx_for(harness.seed_member(org, role=Role.ANALYST))
        _seed(harness, org.id, [_upsert("C1", "Acme"), _upsert("C2", "Globex")])
        page = harness.customer_service.list_customers(
            ctx, CustomerFilter(query="glob"), PageRequest()
        )
        assert page.total == 1
        assert page.items[0].external_customer_id == "C2"


class TestDetail:
    def test_get_customer(self, harness: Harness) -> None:
        org = harness.seed_org()
        ctx = harness.ctx_for(harness.seed_member(org, role=Role.EXECUTIVE))
        _seed(harness, org.id, [_upsert("C1", "Acme", region="EMEA")])
        customer_id = harness.customers.get_by_external_id(org.id, "C1").id  # type: ignore[union-attr]
        dto = harness.customer_service.get_customer(ctx, customer_id)
        assert dto.name == "Acme"
        assert dto.region == "EMEA"

    def test_missing_customer_not_found(self, harness: Harness) -> None:
        org = harness.seed_org()
        ctx = harness.ctx_for(harness.seed_member(org, role=Role.ANALYST))
        with pytest.raises(NotFoundError):
            harness.customer_service.get_customer(ctx, uuid4())

    def test_cross_org_customer_not_found(self, harness: Harness) -> None:
        org_a = harness.seed_org()
        org_b = harness.seed_org()
        ctx_a = harness.ctx_for(harness.seed_member(org_a, role=Role.ANALYST))
        _seed(harness, org_b.id, [_upsert("C1", "Foreign")])
        foreign_id = harness.customers.get_by_external_id(org_b.id, "C1").id  # type: ignore[union-attr]
        with pytest.raises(NotFoundError):
            harness.customer_service.get_customer(ctx_a, foreign_id)


def test_customer_view_allowed_for_every_role(harness: Harness) -> None:
    org = harness.seed_org()
    _seed(harness, org.id, [_upsert("C1", "Acme")])
    for role in Role:
        ctx = harness.ctx_for(harness.seed_member(org, role=role))
        # Must not raise for any role (CUSTOMER_VIEW = all roles).
        harness.customer_service.stats(ctx)
