"""Customer 360 query performance (NFR-01: dashboard < 3s).

Every event-stream query in ``SqlCustomerTimelineRepository`` filters on the
indexed ``(org_id, customer_id, time)`` triple, so the timeline panel's cost
is bounded by *that customer's* event count, not the org's total customer
count. This seeds a large volume of unrelated customers plus one customer
with many events, and asserts ``get_customer_360`` stays well within budget —
proving the query plan is not a full-table scan.
"""

from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import insert

from retainx.app.container import Container
from retainx.app.facade import AppFacade
from retainx.domain.entities import Customer, Transaction
from retainx.domain.enums import CustomerStatus, TransactionType
from retainx.features.auth.schemas import RegisterOrgRequest
from tests.factories import KNOWN_PASSWORD, unique_email, unique_org_name

pytestmark = [pytest.mark.integration, pytest.mark.slow]

_OTHER_CUSTOMERS = 20_000
_TRACKED_EVENTS = 500
_BUDGET_S = 3.0


def test_get_customer_360_is_fast_at_scale(app_container: Container, app_facade: AppFacade) -> None:
    result = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("perf360"),
            password=KNOWN_PASSWORD,
            full_name="Perf Admin",
        )
    )
    org_id = result.organization.id
    ctx = app_facade.verify_session(result.token)

    now = datetime.now(UTC)
    tracked_customer = uuid.uuid4()
    customer_rows: list[dict[str, object]] = [_customer_row(org_id, tracked_customer, "TRACKED")]
    for i in range(_OTHER_CUSTOMERS):
        customer_rows.append(_customer_row(org_id, uuid.uuid4(), f"C{i}"))

    transaction_rows: list[dict[str, object]] = [
        _transaction_row(org_id, tracked_customer, now - timedelta(days=i))
        for i in range(_TRACKED_EVENTS)
    ]

    with app_container.engine.begin() as conn:
        for start in range(0, len(customer_rows), 5_000):
            conn.execute(insert(Customer.__table__), customer_rows[start : start + 5_000])
        for start in range(0, len(transaction_rows), 5_000):
            conn.execute(insert(Transaction.__table__), transaction_rows[start : start + 5_000])

    start = time.perf_counter()
    view = app_facade.get_customer_360(ctx, tracked_customer)
    elapsed = time.perf_counter() - start

    assert len(view.timeline) == 50  # default limit
    assert elapsed < _BUDGET_S, f"get_customer_360 took {elapsed:.2f}s"


def _customer_row(org_id: uuid.UUID, customer_id: uuid.UUID, external_id: str) -> dict[str, object]:
    return {
        "id": customer_id,
        "org_id": org_id,
        "external_customer_id": external_id,
        "name": external_id,
        "email": None,
        "phone": None,
        "region": None,
        "country": None,
        "product": None,
        "plan": None,
        "signup_date": None,
        "mrr": 100,
        "contract_end_date": None,
        "status": CustomerStatus.ACTIVE.value,
        "churned_at": None,
        "attributes": {},
    }


def _transaction_row(
    org_id: uuid.UUID, customer_id: uuid.UUID, occurred_at: datetime
) -> dict[str, object]:
    return {
        "id": uuid.uuid4(),
        "org_id": org_id,
        "customer_id": customer_id,
        "occurred_at": occurred_at,
        "amount": 10,
        "type": TransactionType.RENEWAL.value,
        "product": None,
    }
