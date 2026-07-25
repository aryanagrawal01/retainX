"""Notifications, reports, and System Health metrics end-to-end against real
PostgreSQL (M15 exit criteria): each notification trigger fires for real,
PDFs render with correct data-as-of stamps, and the metrics panel shows live
counters."""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from retainx.app.container import Container
from retainx.app.facade import AppFacade
from retainx.core.auth_context import AuthContext
from retainx.core.pagination import PageRequest
from retainx.domain.entities import ChurnPrediction, MlModel
from retainx.domain.enums import ModelStatus, ModelType, ReportType, RiskBand
from retainx.domain.read_models import CustomerUpsert
from retainx.features.auth.schemas import RegisterOrgRequest
from retainx.features.reports.schemas import GenerateReportRequest
from retainx.infrastructure.repositories import (
    SqlChurnPredictionRepository,
    SqlCustomerRepository,
    SqlMlModelRepository,
)
from tests.factories import KNOWN_PASSWORD, unique_email, unique_org_name

pytestmark = pytest.mark.integration


@pytest.fixture()
def ctx(app_facade: AppFacade) -> AuthContext:
    result = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("notifreport"),
            password=KNOWN_PASSWORD,
            full_name="Admin",
        )
    )
    return app_facade.verify_session(result.token)


def _seed_customer_with_critical_prediction(app_container: Container, org_id: UUID) -> None:
    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        now = app_container.clock.now()
        customers = SqlCustomerRepository(uow.session)
        customers.upsert_batch(
            org_id, [CustomerUpsert(external_customer_id="C1", name="Acme", mrr=Decimal("500"))]
        )
        model = MlModel(
            id=uuid4(),
            org_id=org_id,
            model_type=ModelType.CHURN,
            version=1,
            algorithm="logistic_regression",
            status=ModelStatus.PRODUCTION,
            feature_set_version="fs_v1",
            hyperparameters={},
            metrics={},
            training_rows=600,
            training_data_hash="e" * 64,
            artifact_path="p",
            trained_by=None,
            trained_at=now,
        )
        SqlMlModelRepository(uow.session).add(model)
        uow.session.flush()  # sessions are not autoflushed (session.py)
        customer = customers.get_by_external_id(org_id, "C1")
        assert customer is not None
        SqlChurnPredictionRepository(uow.session).add(
            ChurnPrediction(
                id=uuid4(),
                org_id=org_id,
                customer_id=customer.id,
                model_id=model.id,
                model_version=1,
                feature_set_version="fs_v1",
                feature_snapshot_id=uuid4(),
                scoring_run_id=uuid4(),
                predicted_at=now,
                probability=Decimal("0.9"),
                predicted_churn=True,
                risk_band=RiskBand.CRITICAL,
                prediction_metadata={},
                confidence=Decimal("0.8"),
                shap_values=[],
                reason_codes=["usage_decline"],
            )
        )
        uow.commit()


def test_critical_risk_snapshot_notifies_admin(
    app_container: Container, app_facade: AppFacade, ctx: AuthContext
) -> None:
    _seed_customer_with_critical_prediction(app_container, ctx.org_id)

    app_facade.compute_revenue_risk_snapshot(ctx)

    page = app_facade.list_notifications(ctx, PageRequest())
    assert page.total == 1
    assert page.items[0].type == "critical_risk_customers"
    assert app_facade.unread_notification_count(ctx) == 1

    marked = app_facade.mark_notifications_read(ctx, [page.items[0].id])
    assert marked == 1
    assert app_facade.unread_notification_count(ctx) == 0


def test_generate_and_download_executive_report(
    app_container: Container, app_facade: AppFacade, ctx: AuthContext
) -> None:
    _seed_customer_with_critical_prediction(app_container, ctx.org_id)
    app_facade.compute_revenue_risk_snapshot(ctx)

    report = app_facade.generate_report(
        ctx, GenerateReportRequest(report_type=ReportType.EXECUTIVE)
    )
    assert report.report_type is ReportType.EXECUTIVE
    assert report.data_as_of is not None

    pdf_bytes = app_facade.download_report(ctx, report.id)
    assert pdf_bytes[:5] == b"%PDF-"

    library = app_facade.list_reports(ctx, PageRequest())
    assert library.total == 1
    assert library.items[0].id == report.id


def test_system_health_reflects_a_completed_import(
    app_container: Container, app_facade: AppFacade, ctx: AuthContext
) -> None:
    from retainx.domain.enums import ImportEntityType

    content = b"external_customer_id,name,mrr\nC1,Acme,500\n"
    mapping = {"external_customer_id": "external_customer_id", "name": "name", "mrr": "mrr"}
    job = app_facade.create_import_job(ctx, ImportEntityType.CUSTOMERS, "c.csv", content, mapping)
    app_facade.validate_import_job(ctx, job.id)
    app_facade.execute_import_job(ctx, job.id)

    health = app_facade.get_system_health(ctx)
    by_name = {c.metric_name: c for c in health.counters}
    assert "import_completed" in by_name
    assert by_name["import_completed"].count >= 1


def test_notifications_and_reports_cannot_cross_orgs(
    app_container: Container, app_facade: AppFacade, ctx: AuthContext
) -> None:
    org_b = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("notifreportb"),
            password=KNOWN_PASSWORD,
            full_name="B",
        )
    )
    ctx_b = app_facade.verify_session(org_b.token)
    _seed_customer_with_critical_prediction(app_container, ctx_b.org_id)
    app_facade.compute_revenue_risk_snapshot(ctx_b)
    app_facade.generate_report(ctx_b, GenerateReportRequest(report_type=ReportType.EXECUTIVE))

    assert app_facade.list_notifications(ctx, PageRequest()).total == 0
    assert app_facade.list_reports(ctx, PageRequest()).total == 0
