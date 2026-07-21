"""Health distribution/history query performance (NFR-01: dashboard < 3s).

The distribution is a single grouped SQL query (DISTINCT ON latest per customer,
then GROUP BY band), so it is O(one round trip) regardless of history depth.
This seeds a large volume and asserts the query stays well within budget. The
architecture's nightly target is 100k customers; this runs a scaled-down
volume that still validates the query plan is not row-by-row.
"""

from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import insert

from retainx.app.container import Container
from retainx.app.facade import AppFacade
from retainx.domain.entities import HealthScore
from retainx.domain.enums import HealthBand
from retainx.features.auth.schemas import RegisterOrgRequest
from tests.factories import KNOWN_PASSWORD, unique_email, unique_org_name

pytestmark = [pytest.mark.integration, pytest.mark.slow]

_CUSTOMERS = 20_000
_DISTRIBUTION_BUDGET_S = 3.0
_HISTORY_BUDGET_S = 1.0
_BANDS = [b.value for b in HealthBand]


def test_distribution_and_history_are_fast(app_container: Container, app_facade: AppFacade) -> None:
    result = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("perf"),
            password=KNOWN_PASSWORD,
            full_name="Perf Admin",
        )
    )
    org_id = result.organization.id
    ctx = app_facade.verify_session(result.token)

    now = datetime.now(UTC)
    tracked_customer = uuid.uuid4()
    rows: list[dict[str, object]] = []
    for i in range(_CUSTOMERS):
        customer_id = tracked_customer if i == 0 else uuid.uuid4()
        band = _BANDS[i % len(_BANDS)]
        # Two scores per customer so DISTINCT-ON-latest has real work to do.
        rows.append(_row(org_id, customer_id, band, now - timedelta(days=1), 40.0))
        rows.append(_row(org_id, customer_id, band, now, 60.0))

    # Bulk insert via the engine (superuser bypasses RLS); chunked to bound memory.
    with app_container.engine.begin() as conn:
        for start in range(0, len(rows), 5_000):
            conn.execute(insert(HealthScore.__table__), rows[start : start + 5_000])

    start = time.perf_counter()
    distribution = app_facade.get_health_distribution(ctx)
    elapsed = time.perf_counter() - start
    assert distribution.total == _CUSTOMERS
    assert elapsed < _DISTRIBUTION_BUDGET_S, f"distribution took {elapsed:.2f}s"

    start = time.perf_counter()
    history = app_facade.get_health_history(ctx, tracked_customer)
    elapsed = time.perf_counter() - start
    assert len(history) == 2
    assert elapsed < _HISTORY_BUDGET_S, f"history took {elapsed:.2f}s"


def _row(
    org_id: uuid.UUID, customer_id: uuid.UUID, band: str, computed_at: datetime, score: float
) -> dict[str, object]:
    return {
        "id": uuid.uuid4(),
        "org_id": org_id,
        "customer_id": customer_id,
        "computed_at": computed_at,
        "score": score,
        "band": band,
        "pillar_breakdown": {},
    }
