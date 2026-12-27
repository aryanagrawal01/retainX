"""ImportService orchestration: lifecycle, thresholds, upsert, events, RBAC."""

from __future__ import annotations

from decimal import Decimal

import pytest

from retainx.core.exceptions import (
    NotFoundError,
    PermissionDeniedError,
    UnsupportedFileError,
    ValidationError,
)
from retainx.core.pagination import PageRequest
from retainx.domain.enums import CustomerStatus, ImportEntityType, ImportJobStatus, Role
from retainx.domain.read_models import CustomerUpsert
from tests.harness import Harness

CUSTOMER_MAPPING = {
    "external_customer_id": "external_customer_id",
    "name": "name",
    "mrr": "mrr",
    "status": "status",
}


def _customer_csv(rows: list[tuple[str, str, str, str]]) -> bytes:
    header = "external_customer_id,name,mrr,status\n"
    body = "".join(f"{a},{b},{c},{d}\n" for a, b, c, d in rows)
    return (header + body).encode("utf-8")


@pytest.fixture()
def harness() -> Harness:
    return Harness()


@pytest.fixture()
def admin_ctx(harness: Harness):  # noqa: ANN202
    org = harness.seed_org()
    return harness.ctx_for(harness.seed_member(org, role=Role.ADMIN))


def _run_customer_import(harness: Harness, ctx, content: bytes):  # noqa: ANN001, ANN202
    job = harness.import_service.create_import_job(
        ctx, ImportEntityType.CUSTOMERS, "customers.csv", content, CUSTOMER_MAPPING
    )
    harness.import_service.validate_job(ctx, job.id)
    return harness.import_service.execute_job(ctx, job.id)


class TestHappyPath:
    def test_full_import_persists_customers(
        self, harness: Harness, admin_ctx
    ) -> None:  # noqa: ANN001
        content = _customer_csv(
            [("C1", "Acme", "100", "active"), ("C2", "Globex", "200", "churned")]
        )
        done = _run_customer_import(harness, admin_ctx, content)
        assert done.status is ImportJobStatus.COMPLETED
        assert len(harness.customers.rows) == 2
        acme = harness.customers.get_by_external_id(admin_ctx.org_id, "C1")
        assert acme is not None
        assert acme.mrr == Decimal("100")
        assert harness.audit_repo.has_action(admin_ctx.org_id, "import.completed")

    def test_completion_notifies_the_importing_user_and_records_a_metric(
        self, harness: Harness, admin_ctx
    ) -> None:  # noqa: ANN001
        content = _customer_csv([("C1", "Acme", "100", "active")])
        _run_customer_import(harness, admin_ctx, content)

        assert harness.notification_service.unread_count(admin_ctx) == 1
        notifs = harness.notification_service.list_notifications(admin_ctx, PageRequest())
        assert notifs.items[0].type == "import_completed"

        health = harness.metrics_service.get_system_health(admin_ctx)
        by_name = {c.metric_name: c for c in health.counters}
        assert by_name["import_completed"].count == 1

    def test_lifecycle_states_progress(self, harness: Harness, admin_ctx) -> None:  # noqa: ANN001
        content = _customer_csv([("C1", "Acme", "100", "active")])
        job = harness.import_service.create_import_job(
            admin_ctx, ImportEntityType.CUSTOMERS, "c.csv", content, CUSTOMER_MAPPING
        )
        assert job.status is ImportJobStatus.PENDING
        report = harness.import_service.validate_job(admin_ctx, job.id)
        assert report.status is ImportJobStatus.VALIDATING
        assert not report.will_fail
        done = harness.import_service.execute_job(admin_ctx, job.id)
        assert done.status is ImportJobStatus.COMPLETED

    def test_reimport_upserts_by_external_id(
        self, harness: Harness, admin_ctx
    ) -> None:  # noqa: ANN001
        _run_customer_import(harness, admin_ctx, _customer_csv([("C1", "Acme", "100", "active")]))
        _run_customer_import(
            harness, admin_ctx, _customer_csv([("C1", "Acme Renamed", "150", "active")])
        )
        assert len(harness.customers.rows) == 1  # updated, not duplicated
        acme = harness.customers.get_by_external_id(admin_ctx.org_id, "C1")
        assert acme is not None
        assert acme.name == "Acme Renamed"
        assert acme.mrr == Decimal("150")


class TestPartialAndFailure:
    def test_some_invalid_rows_partial(self, harness: Harness, admin_ctx) -> None:  # noqa: ANN001
        # One valid, one invalid (bad mrr) -> under threshold -> partial.
        content = _customer_csv(
            [("C1", "Acme", "100", "active"), ("C2", "Globex", "notnum", "active")]
        )
        job = harness.import_service.create_import_job(
            admin_ctx, ImportEntityType.CUSTOMERS, "c.csv", content, CUSTOMER_MAPPING
        )
        report = harness.import_service.validate_job(admin_ctx, job.id)
        assert report.valid_rows == 1
        assert report.invalid_rows == 1
        assert not report.will_fail
        done = harness.import_service.execute_job(admin_ctx, job.id)
        assert done.status is ImportJobStatus.PARTIALLY_COMPLETED
        assert len(harness.customers.rows) == 1
        assert harness.audit_repo.has_action(admin_ctx.org_id, "import.partially_completed")

    def test_over_threshold_fails_validation(
        self, harness: Harness, admin_ctx
    ) -> None:  # noqa: ANN001
        # 3 of 4 invalid -> over 50% -> job fails, nothing imported.
        content = _customer_csv(
            [
                ("C1", "Acme", "100", "active"),
                ("C2", "B", "bad", "active"),
                ("C3", "C", "bad", "active"),
                ("C4", "D", "bad", "active"),
            ]
        )
        job = harness.import_service.create_import_job(
            admin_ctx, ImportEntityType.CUSTOMERS, "c.csv", content, CUSTOMER_MAPPING
        )
        report = harness.import_service.validate_job(admin_ctx, job.id)
        assert report.will_fail
        assert report.status is ImportJobStatus.FAILED
        # Executing a failed job is rejected.
        with pytest.raises(ValidationError):
            harness.import_service.execute_job(admin_ctx, job.id)
        assert len(harness.customers.rows) == 0

    def test_empty_data_rows_fail(self, harness: Harness, admin_ctx) -> None:  # noqa: ANN001
        content = b"external_customer_id,name,mrr,status\n"
        job = harness.import_service.create_import_job(
            admin_ctx, ImportEntityType.CUSTOMERS, "c.csv", content, CUSTOMER_MAPPING
        )
        report = harness.import_service.validate_job(admin_ctx, job.id)
        assert report.will_fail
        assert report.status is ImportJobStatus.FAILED

    def test_error_report_available_when_invalid(
        self, harness: Harness, admin_ctx
    ) -> None:  # noqa: ANN001
        content = _customer_csv(
            [("C1", "Acme", "100", "active"), ("C2", "Globex", "bad", "active")]
        )
        job = harness.import_service.create_import_job(
            admin_ctx, ImportEntityType.CUSTOMERS, "c.csv", content, CUSTOMER_MAPPING
        )
        harness.import_service.validate_job(admin_ctx, job.id)
        report_csv = harness.import_service.download_error_report(admin_ctx, job.id)
        assert b"mrr" in report_csv
        assert b"row_number" in report_csv


class TestEvents:
    def test_transactions_attach_to_existing_customer(
        self, harness: Harness, admin_ctx
    ) -> None:  # noqa: ANN001
        harness.customers.upsert_batch(
            admin_ctx.org_id,
            [CustomerUpsert(external_customer_id="C1", name="Acme", mrr=Decimal("100"))],
        )
        content = b"external_customer_id,occurred_at,amount,type\n" b"C1,2026-07-20,50,purchase\n"
        mapping = {
            "external_customer_id": "external_customer_id",
            "occurred_at": "occurred_at",
            "amount": "amount",
            "type": "type",
        }
        job = harness.import_service.create_import_job(
            admin_ctx, ImportEntityType.TRANSACTIONS, "tx.csv", content, mapping
        )
        harness.import_service.validate_job(admin_ctx, job.id)
        done = harness.import_service.execute_job(admin_ctx, job.id)
        assert done.status is ImportJobStatus.COMPLETED
        assert len(harness.events.transactions) == 1

    def test_unmatched_customer_ref_is_partial(
        self, harness: Harness, admin_ctx
    ) -> None:  # noqa: ANN001
        # No customer C9 exists -> the row is skipped as unmatched -> partial.
        content = b"external_customer_id,occurred_at,amount,type\n" b"C9,2026-07-20,50,purchase\n"
        mapping = {
            "external_customer_id": "external_customer_id",
            "occurred_at": "occurred_at",
            "amount": "amount",
            "type": "type",
        }
        job = harness.import_service.create_import_job(
            admin_ctx, ImportEntityType.TRANSACTIONS, "tx.csv", content, mapping
        )
        harness.import_service.validate_job(admin_ctx, job.id)
        done = harness.import_service.execute_job(admin_ctx, job.id)
        assert done.status is ImportJobStatus.PARTIALLY_COMPLETED
        assert len(harness.events.transactions) == 0
        assert "unknown customers" in (done.message or "")


class TestGuardsAndValidation:
    def test_readonly_cannot_import(self, harness: Harness) -> None:
        org = harness.seed_org()
        ro_ctx = harness.ctx_for(harness.seed_member(org, role=Role.READONLY))
        with pytest.raises(PermissionDeniedError):
            harness.import_service.create_import_job(
                ro_ctx,
                ImportEntityType.CUSTOMERS,
                "c.csv",
                _customer_csv([("C1", "Acme", "100", "active")]),
                CUSTOMER_MAPPING,
            )
        assert harness.audit_repo.has_action(org.id, "permission.denied")

    def test_bad_mapping_rejected_at_create(
        self, harness: Harness, admin_ctx
    ) -> None:  # noqa: ANN001
        with pytest.raises(ValidationError, match="not mapped"):
            harness.import_service.create_import_job(
                admin_ctx,
                ImportEntityType.CUSTOMERS,
                "c.csv",
                _customer_csv([("C1", "Acme", "100", "active")]),
                {"external_customer_id": "external_customer_id"},  # missing name
            )

    def test_unsupported_extension_rejected(
        self, harness: Harness, admin_ctx
    ) -> None:  # noqa: ANN001
        with pytest.raises(UnsupportedFileError):
            harness.import_service.create_import_job(
                admin_ctx, ImportEntityType.CUSTOMERS, "c.json", b"{}", CUSTOMER_MAPPING
            )

    def test_empty_file_rejected(self, harness: Harness, admin_ctx) -> None:  # noqa: ANN001
        with pytest.raises(UnsupportedFileError):
            harness.import_service.create_import_job(
                admin_ctx, ImportEntityType.CUSTOMERS, "c.csv", b"", CUSTOMER_MAPPING
            )

    def test_cannot_execute_before_validate(
        self, harness: Harness, admin_ctx
    ) -> None:  # noqa: ANN001
        job = harness.import_service.create_import_job(
            admin_ctx,
            ImportEntityType.CUSTOMERS,
            "c.csv",
            _customer_csv([("C1", "Acme", "100", "active")]),
            CUSTOMER_MAPPING,
        )
        with pytest.raises(ValidationError, match="cannot be executed"):
            harness.import_service.execute_job(admin_ctx, job.id)


class TestReads:
    def test_preview_suggests_mapping(self, harness: Harness, admin_ctx) -> None:  # noqa: ANN001
        preview = harness.import_service.preview(
            admin_ctx,
            ImportEntityType.CUSTOMERS,
            "c.csv",
            _customer_csv([("C1", "Acme", "100", "active")]),
        )
        assert preview.suggested_mapping["external_customer_id"] == "external_customer_id"
        assert any(f.required for f in preview.canonical_fields)

    def test_get_profile_after_validate(self, harness: Harness, admin_ctx) -> None:  # noqa: ANN001
        job = harness.import_service.create_import_job(
            admin_ctx,
            ImportEntityType.CUSTOMERS,
            "c.csv",
            _customer_csv([("C1", "Acme", "100", "active")]),
            CUSTOMER_MAPPING,
        )
        harness.import_service.validate_job(admin_ctx, job.id)
        profile = harness.import_service.get_profile(admin_ctx, job.id)
        assert "health_score" in profile.profile
        assert profile.profile["row_count"] == 1

    def test_list_jobs(self, harness: Harness, admin_ctx) -> None:  # noqa: ANN001
        for _ in range(3):
            harness.import_service.create_import_job(
                admin_ctx,
                ImportEntityType.CUSTOMERS,
                "c.csv",
                _customer_csv([("C1", "Acme", "100", "active")]),
                CUSTOMER_MAPPING,
            )
        page = harness.import_service.list_jobs(admin_ctx, PageRequest())
        assert page.total == 3

    def test_get_missing_job_not_found(self, harness: Harness, admin_ctx) -> None:  # noqa: ANN001
        from uuid import uuid4

        with pytest.raises(NotFoundError):
            harness.import_service.get_job(admin_ctx, uuid4())


def test_status_enum_default_applied(harness: Harness, admin_ctx) -> None:  # noqa: ANN001
    # A row with no status maps to the ACTIVE default (records builder).
    content = b"external_customer_id,name,mrr\nC1,Acme,100\n"
    mapping = {"external_customer_id": "external_customer_id", "name": "name", "mrr": "mrr"}
    job = harness.import_service.create_import_job(
        admin_ctx, ImportEntityType.CUSTOMERS, "c.csv", content, mapping
    )
    harness.import_service.validate_job(admin_ctx, job.id)
    harness.import_service.execute_job(admin_ctx, job.id)
    customer = harness.customers.get_by_external_id(admin_ctx.org_id, "C1")
    assert customer is not None
    assert customer.status is CustomerStatus.ACTIVE
