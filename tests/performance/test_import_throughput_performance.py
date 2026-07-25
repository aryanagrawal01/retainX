"""CSV import throughput (NFR-03: >= 5k validated rows/s for the canonical
customer schema). Times ``execute_job`` -- the batch-upsert persistence step
-- separately from validation, since NFR-03 is about the validated-row
processing rate, not upload/parse overhead."""

from __future__ import annotations

import time

import pytest

from retainx.app.facade import AppFacade
from retainx.core.auth_context import AuthContext
from retainx.domain.enums import ImportEntityType
from retainx.features.auth.schemas import RegisterOrgRequest
from tests.factories import KNOWN_PASSWORD, unique_email, unique_org_name

pytestmark = [pytest.mark.integration, pytest.mark.slow]

_ROWS = 100_000
_NFR_03_ROWS_PER_S = 5_000
_BUDGET_S = _ROWS / _NFR_03_ROWS_PER_S

_MAPPING = {
    "external_customer_id": "external_customer_id",
    "name": "name",
    "mrr": "mrr",
}


def _customer_csv(rows: int) -> bytes:
    header = "external_customer_id,name,mrr\n"
    body = "".join(f"C{i},Customer {i},{100 + (i % 500)}\n" for i in range(rows))
    return (header + body).encode("utf-8")


def test_execute_job_meets_nfr_03_throughput(app_facade: AppFacade) -> None:
    result = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("perfimport"),
            password=KNOWN_PASSWORD,
            full_name="Perf Admin",
        )
    )
    ctx: AuthContext = app_facade.verify_session(result.token)

    content = _customer_csv(_ROWS)
    job = app_facade.create_import_job(
        ctx, ImportEntityType.CUSTOMERS, "customers.csv", content, _MAPPING
    )
    report = app_facade.validate_import_job(ctx, job.id)
    assert report.total_rows == _ROWS
    assert report.valid_rows == _ROWS

    start = time.perf_counter()
    completed = app_facade.execute_import_job(ctx, job.id)
    elapsed = time.perf_counter() - start

    assert completed.valid_rows == _ROWS
    rate_per_s = _ROWS / elapsed
    assert elapsed < _BUDGET_S, (
        f"importing {_ROWS} rows took {elapsed:.1f}s "
        f"({rate_per_s:.0f} rows/s, budget {_NFR_03_ROWS_PER_S} rows/s)"
    )
