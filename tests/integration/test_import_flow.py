"""End-to-end import pipeline against real PostgreSQL (M3 exit criterion).

Drives the whole flow through the application facade: register -> upload ->
validate -> execute, then verifies customers are persisted, the data profile
is stored (with drift on a second import), events attach to customers, and
partial/failure paths behave.
"""

from __future__ import annotations

from uuid import UUID

import pytest

from retainx.app.facade import AppFacade
from retainx.core.auth_context import AuthContext
from retainx.core.exceptions import ValidationError
from retainx.core.pagination import PageRequest
from retainx.domain.enums import CustomerStatus, ImportEntityType, ImportJobStatus
from retainx.domain.read_models import CustomerFilter
from retainx.features.auth.schemas import RegisterOrgRequest
from tests.factories import KNOWN_PASSWORD, unique_email, unique_org_name

pytestmark = pytest.mark.integration

CUSTOMER_MAPPING = {
    "external_customer_id": "external_customer_id",
    "name": "name",
    "mrr": "mrr",
    "region": "region",
    "status": "status",
}


def _customer_csv(rows: list[tuple[str, str, str, str, str]]) -> bytes:
    header = "external_customer_id,name,mrr,region,status\n"
    return (header + "".join(",".join(r) + "\n" for r in rows)).encode("utf-8")


@pytest.fixture()
def ctx(app_facade: AppFacade) -> AuthContext:
    result = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("import"),
            password=KNOWN_PASSWORD,
            full_name="Import Admin",
        )
    )
    return app_facade.verify_session(result.token)


def _import(
    app_facade: AppFacade,
    ctx: AuthContext,
    content: bytes,
    mapping: dict[str, str],
    entity: ImportEntityType = ImportEntityType.CUSTOMERS,
) -> UUID:
    job = app_facade.create_import_job(ctx, entity, "data.csv", content, mapping)
    app_facade.validate_import_job(ctx, job.id)
    done = app_facade.execute_import_job(ctx, job.id)
    return done.id


def test_full_customer_import_persists_and_profiles(
    app_facade: AppFacade, ctx: AuthContext
) -> None:
    content = _customer_csv(
        [
            ("C1", "Acme", "100", "EMEA", "active"),
            ("C2", "Globex", "200", "APAC", "churned"),
        ]
    )
    job_id = _import(app_facade, ctx, content, CUSTOMER_MAPPING)

    done = app_facade.get_import_job(ctx, job_id)
    assert done.status is ImportJobStatus.COMPLETED
    assert done.valid_rows == 2

    stats = app_facade.customer_stats(ctx)
    assert stats.total == 2
    assert stats.by_status["active"] == 1
    assert stats.by_status["churned"] == 1

    profile = app_facade.get_data_profile(ctx, job_id).profile
    assert profile["row_count"] == 2
    assert 0 <= profile["health_score"] <= 100

    listed = app_facade.list_customers(ctx, CustomerFilter(query="Acme"), PageRequest())
    assert listed.total == 1
    assert listed.items[0].status is CustomerStatus.ACTIVE


def test_reimport_upserts_and_reports_drift(app_facade: AppFacade, ctx: AuthContext) -> None:
    _import(
        app_facade, ctx, _customer_csv([("C1", "Acme", "100", "EMEA", "active")]), CUSTOMER_MAPPING
    )
    second = _import(
        app_facade,
        ctx,
        _customer_csv(
            [
                ("C1", "Acme Renamed", "150", "EMEA", "active"),
                ("C2", "Globex", "200", "APAC", "active"),
            ]
        ),
        CUSTOMER_MAPPING,
    )

    stats = app_facade.customer_stats(ctx)
    assert stats.total == 2  # C1 updated, C2 inserted

    profile = app_facade.get_data_profile(ctx, second).profile
    assert profile["drift"] is not None
    assert profile["drift"]["baseline_row_count"] == 1
    assert profile["drift"]["row_count_delta"] == 1


def test_partial_import_skips_invalid_rows(app_facade: AppFacade, ctx: AuthContext) -> None:
    content = _customer_csv(
        [("C1", "Acme", "100", "EMEA", "active"), ("C2", "Bad", "notnum", "APAC", "active")]
    )
    job = app_facade.create_import_job(
        ctx, ImportEntityType.CUSTOMERS, "data.csv", content, CUSTOMER_MAPPING
    )
    report = app_facade.validate_import_job(ctx, job.id)
    assert report.valid_rows == 1
    assert report.invalid_rows == 1
    assert not report.will_fail

    done = app_facade.execute_import_job(ctx, job.id)
    assert done.status is ImportJobStatus.PARTIALLY_COMPLETED
    assert app_facade.customer_stats(ctx).total == 1

    error_csv = app_facade.download_error_report(ctx, job.id)
    assert b"mrr" in error_csv


def test_over_threshold_fails_and_persists_nothing(app_facade: AppFacade, ctx: AuthContext) -> None:
    content = _customer_csv(
        [
            ("C1", "Acme", "100", "EMEA", "active"),
            ("C2", "B", "bad", "x", "active"),
            ("C3", "C", "bad", "x", "active"),
            ("C4", "D", "bad", "x", "active"),
        ]
    )
    job = app_facade.create_import_job(
        ctx, ImportEntityType.CUSTOMERS, "data.csv", content, CUSTOMER_MAPPING
    )
    report = app_facade.validate_import_job(ctx, job.id)
    assert report.will_fail
    assert report.status is ImportJobStatus.FAILED
    with pytest.raises(ValidationError):
        app_facade.execute_import_job(ctx, job.id)
    assert app_facade.customer_stats(ctx).total == 0


def test_event_import_attaches_to_customers(app_facade: AppFacade, ctx: AuthContext) -> None:
    _import(
        app_facade, ctx, _customer_csv([("C1", "Acme", "100", "EMEA", "active")]), CUSTOMER_MAPPING
    )

    tx_csv = (
        b"external_customer_id,occurred_at,amount,type\n"
        b"C1,2026-07-20,50,purchase\n"
        b"C9,2026-07-20,10,purchase\n"  # unmatched customer
    )
    mapping = {
        "external_customer_id": "external_customer_id",
        "occurred_at": "occurred_at",
        "amount": "amount",
        "type": "type",
    }
    job = app_facade.create_import_job(
        ctx, ImportEntityType.TRANSACTIONS, "tx.csv", tx_csv, mapping
    )
    app_facade.validate_import_job(ctx, job.id)
    done = app_facade.execute_import_job(ctx, job.id)
    # One row imported, one unmatched -> partial.
    assert done.status is ImportJobStatus.PARTIALLY_COMPLETED
    assert "unknown customers" in (done.message or "")


def test_import_audit_trail(app_facade: AppFacade, ctx: AuthContext) -> None:
    _import(
        app_facade, ctx, _customer_csv([("C1", "Acme", "100", "EMEA", "active")]), CUSTOMER_MAPPING
    )
    actions = {e.action for e in app_facade.list_audit_logs(ctx, PageRequest(page_size=50)).items}
    assert "import.created" in actions
    assert "import.validated" in actions
    assert "import.completed" in actions
