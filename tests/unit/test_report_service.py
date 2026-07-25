"""ReportService: generation of all four report types, the report library,
download, and RBAC (FR-REP-01/02/03)."""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

import pytest

from retainx.core.exceptions import PermissionDeniedError, ValidationError
from retainx.core.pagination import PageRequest
from retainx.domain.entities import ActionCatalog
from retainx.domain.enums import ActionCategory, ReportType, Role
from retainx.domain.read_models import CustomerUpsert
from retainx.features.campaigns.schemas import CohortFilterDTO, CreateCampaignRequest
from retainx.features.reports.schemas import GenerateReportRequest
from tests.harness import Harness


@pytest.fixture()
def harness() -> Harness:
    return Harness()


@pytest.fixture()
def admin_ctx(harness: Harness):  # noqa: ANN201
    org = harness.seed_org()
    return harness.ctx_for(harness.seed_member(org, role=Role.ADMIN))


def _seed_customer(harness: Harness, org_id) -> uuid4:  # noqa: ANN001
    harness.customers.upsert_batch(
        org_id, [CustomerUpsert(external_customer_id="C1", name="Acme", mrr=Decimal("100"))]
    )
    return harness.customers.get_by_external_id(org_id, "C1").id  # type: ignore[union-attr]


def _seed_campaign(harness: Harness, ctx) -> uuid4:  # noqa: ANN001
    harness.action_catalog.add(
        ActionCatalog(
            id=uuid4(),
            org_id=ctx.org_id,
            code="email",
            name="Retention email",
            category=ActionCategory.TOUCH,
            default_cost=Decimal("5.00"),
            default_success_prob=Decimal("0.10000"),
            parameters_schema={},
            is_active=True,
        )
    )
    campaign = harness.campaign_service.create_campaign(
        ctx,
        CreateCampaignRequest(
            name="Win-back",
            action_code="email",
            budget=Decimal("1000"),
            cost_per_customer=Decimal("10"),
            cohort_filter=CohortFilterDTO(),
        ),
    )
    return campaign.id


class TestGenerateReport:
    def test_executive_report_generates_with_no_data(
        self, harness: Harness, admin_ctx
    ) -> None:  # noqa: ANN001
        report = harness.report_service.generate_report(
            admin_ctx, GenerateReportRequest(report_type=ReportType.EXECUTIVE)
        )
        assert report.report_type is ReportType.EXECUTIVE
        pdf_bytes = harness.report_service.download_report(admin_ctx, report.id)
        assert pdf_bytes[:5] == b"%PDF-"

    def test_board_report_generates(self, harness: Harness, admin_ctx) -> None:  # noqa: ANN001
        report = harness.report_service.generate_report(
            admin_ctx, GenerateReportRequest(report_type=ReportType.BOARD)
        )
        assert report.report_type is ReportType.BOARD

    def test_campaign_report_requires_campaign_id(
        self, harness: Harness, admin_ctx
    ) -> None:  # noqa: ANN001
        with pytest.raises(ValidationError):
            harness.report_service.generate_report(
                admin_ctx, GenerateReportRequest(report_type=ReportType.CAMPAIGN)
            )

    def test_campaign_report_generates(self, harness: Harness, admin_ctx) -> None:  # noqa: ANN001
        campaign_id = _seed_campaign(harness, admin_ctx)
        report = harness.report_service.generate_report(
            admin_ctx,
            GenerateReportRequest(report_type=ReportType.CAMPAIGN, campaign_id=campaign_id),
        )
        assert report.report_type is ReportType.CAMPAIGN
        assert "Win-back" in report.title

    def test_customer_report_requires_customer_id(
        self, harness: Harness, admin_ctx
    ) -> None:  # noqa: ANN001
        with pytest.raises(ValidationError):
            harness.report_service.generate_report(
                admin_ctx, GenerateReportRequest(report_type=ReportType.CUSTOMER)
            )

    def test_customer_report_generates(self, harness: Harness, admin_ctx) -> None:  # noqa: ANN001
        customer_id = _seed_customer(harness, admin_ctx.org_id)
        report = harness.report_service.generate_report(
            admin_ctx,
            GenerateReportRequest(report_type=ReportType.CUSTOMER, customer_id=customer_id),
        )
        assert report.report_type is ReportType.CUSTOMER
        assert "Acme" in report.title


class TestLibrary:
    def test_list_reports_returns_generated_reports(
        self, harness: Harness, admin_ctx
    ) -> None:  # noqa: ANN001
        harness.report_service.generate_report(
            admin_ctx, GenerateReportRequest(report_type=ReportType.EXECUTIVE)
        )
        harness.report_service.generate_report(
            admin_ctx, GenerateReportRequest(report_type=ReportType.BOARD)
        )
        page = harness.report_service.list_reports(admin_ctx, PageRequest())
        assert page.total == 2

    def test_audit_records_report_generation(
        self, harness: Harness, admin_ctx
    ) -> None:  # noqa: ANN001
        harness.report_service.generate_report(
            admin_ctx, GenerateReportRequest(report_type=ReportType.EXECUTIVE)
        )
        assert harness.audit_repo.has_action(admin_ctx.org_id, "report.generated")


class TestGuards:
    def test_readonly_cannot_generate(self, harness: Harness) -> None:
        org = harness.seed_org()
        ctx = harness.ctx_for(harness.seed_member(org, role=Role.READONLY))
        with pytest.raises(PermissionDeniedError):
            harness.report_service.generate_report(
                ctx, GenerateReportRequest(report_type=ReportType.EXECUTIVE)
            )

    def test_every_role_can_view_the_library(self, harness: Harness) -> None:
        org = harness.seed_org()
        for role in Role:
            ctx = harness.ctx_for(harness.seed_member(org, role=role))
            harness.report_service.list_reports(ctx, PageRequest())
