"""Customer timeline repository against real PostgreSQL: merged ordering
across all five event streams, limiting, and tenant scoping."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from retainx.app.container import Container
from retainx.app.facade import AppFacade
from retainx.domain.entities import NpsResponse, Payment, SupportTicket, Transaction, UsageEvent
from retainx.domain.enums import PaymentStatus, Sentiment, TicketSeverity, TransactionType
from retainx.domain.read_models import CustomerUpsert
from retainx.features.auth.schemas import RegisterOrgRequest
from retainx.infrastructure.repositories import SqlCustomerRepository, SqlCustomerTimelineRepository
from tests.factories import KNOWN_PASSWORD, unique_email, unique_org_name

pytestmark = pytest.mark.integration

NOW = datetime(2026, 7, 20, 12, 0, tzinfo=UTC)


@pytest.fixture()
def org_id(app_facade: AppFacade) -> UUID:
    result = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("timeline"),
            password=KNOWN_PASSWORD,
            full_name="Timeline Admin",
        )
    )
    return result.organization.id


def _seed_events(app_container: Container, org_id: UUID) -> UUID:
    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        customers = SqlCustomerRepository(uow.session)
        customers.upsert_batch(
            org_id, [CustomerUpsert(external_customer_id="C1", name="C1", mrr=Decimal("100"))]
        )
        uow.session.flush()  # sessions are not autoflushed (session.py)
        customer = customers.get_by_external_id(org_id, "C1")
        assert customer is not None
        customer_id = customer.id

        uow.session.add(
            Transaction(
                id=uuid4(),
                org_id=org_id,
                customer_id=customer_id,
                occurred_at=NOW - timedelta(days=1),
                amount=Decimal("50.00"),
                type=TransactionType.RENEWAL,
                product="Core",
            )
        )
        uow.session.add(
            UsageEvent(
                id=uuid4(),
                org_id=org_id,
                customer_id=customer_id,
                occurred_at=NOW - timedelta(days=2),
                event_type="login",
                quantity=Decimal("1"),
            )
        )
        uow.session.add(
            SupportTicket(
                id=uuid4(),
                org_id=org_id,
                customer_id=customer_id,
                opened_at=NOW - timedelta(days=3),
                severity=TicketSeverity.HIGH,
                category="billing",
                sentiment=Sentiment.NEGATIVE,
                is_complaint=True,
            )
        )
        uow.session.add(
            Payment(
                id=uuid4(),
                org_id=org_id,
                customer_id=customer_id,
                due_date=date(2026, 7, 15),
                paid_date=date(2026, 7, 16),
                amount=Decimal("100.00"),
                status=PaymentStatus.LATE,
            )
        )
        uow.session.add(
            NpsResponse(
                id=uuid4(),
                org_id=org_id,
                customer_id=customer_id,
                responded_at=date(2026, 7, 10),
                score=8,
                comment="Good",
            )
        )
        uow.commit()
        return customer_id


def test_list_for_customer_merges_and_sorts_all_streams(
    app_container: Container, org_id: UUID
) -> None:
    customer_id = _seed_events(app_container, org_id)

    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        entries = SqlCustomerTimelineRepository(uow.session).list_for_customer(org_id, customer_id)

    assert len(entries) == 5
    kinds = [e.kind for e in entries]
    assert set(kinds) == {
        "transaction",
        "usage_event",
        "support_ticket",
        "payment",
        "nps_response",
    }
    # Descending by occurred_at: transaction (1d ago) is the most recent.
    assert entries[0].kind == "transaction"
    assert all(
        entries[i].occurred_at >= entries[i + 1].occurred_at for i in range(len(entries) - 1)
    )


def test_list_for_customer_respects_limit(app_container: Container, org_id: UUID) -> None:
    customer_id = _seed_events(app_container, org_id)

    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        entries = SqlCustomerTimelineRepository(uow.session).list_for_customer(
            org_id, customer_id, limit=2
        )
    assert len(entries) == 2


def test_customers_are_tenant_scoped(app_facade: AppFacade, app_container: Container) -> None:
    org_a = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("timea"),
            password=KNOWN_PASSWORD,
            full_name="A",
        )
    ).organization.id
    org_b = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("timeb"),
            password=KNOWN_PASSWORD,
            full_name="B",
        )
    ).organization.id
    customer_id = _seed_events(app_container, org_a)

    with app_container.unit_of_work() as uow:
        uow.bind_org(org_b)
        entries = SqlCustomerTimelineRepository(uow.session).list_for_customer(org_b, customer_id)
    assert entries == []
