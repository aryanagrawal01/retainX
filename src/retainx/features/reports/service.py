"""ReportService: PDF generation for the four v1.0 report types and the
report library (FR-REP-01/02/03).

Same architectural exception as ``CopilotService`` (ADR-0011 decision 1,
ADR-0015 decision 1): gathers report content by calling other services'
read-only accessor methods directly rather than duplicating their logic or
touching their repositories — every call here is a pure read, so there is no
nested-transaction risk, and each service's own permission guard still
applies to what this report is allowed to include.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from retainx.core.auth_context import AuthContext
from retainx.core.authz import AccessGuard, Permission
from retainx.core.exceptions import NotFoundError, ValidationError
from retainx.core.pagination import Page, PageRequest
from retainx.core.time import Clock
from retainx.domain.entities import Report
from retainx.domain.enums import CampaignStatus, ReportType
from retainx.domain.interfaces.gateways import FileStore
from retainx.domain.interfaces.repositories import ReportRepository
from retainx.domain.interfaces.uow import UnitOfWorkFactory
from retainx.features.audit.actions import AuditAction
from retainx.features.audit.service import AuditWriter
from retainx.features.campaigns.schemas import CampaignDTO, CampaignPerformanceDTO
from retainx.features.campaigns.service import CampaignService
from retainx.features.customers.service import CustomerService
from retainx.features.health.service import HealthService
from retainx.features.organization.service import OrganizationService
from retainx.features.reports.pdf import (
    build_board_report,
    build_campaign_report,
    build_customer_report,
    build_executive_report,
)
from retainx.features.reports.schemas import GenerateReportRequest, ReportDTO
from retainx.features.revenue_risk.service import RevenueRiskService
from retainx.features.root_cause.service import RootCauseService

ReportRepoFactory = Callable[[Session], ReportRepository]
_RenderResult = tuple[str, bytes, datetime, dict[str, object]]

_TREND_WINDOW_DAYS = 90
_ACTIVE_CAMPAIGN_LIMIT = 10
_TITLES = {
    ReportType.EXECUTIVE: "Executive Summary",
    ReportType.BOARD: "Board Report",
    ReportType.CAMPAIGN: "Campaign Report",
    ReportType.CUSTOMER: "Customer Report",
}


class ReportService:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        reports: ReportRepoFactory,
        file_store: FileStore,
        organization: OrganizationService,
        revenue_risk: RevenueRiskService,
        health: HealthService,
        root_cause: RootCauseService,
        campaigns: CampaignService,
        customers: CustomerService,
        audit: AuditWriter,
        guard: AccessGuard,
        clock: Clock,
    ) -> None:
        self._uow_factory = uow_factory
        self._reports = reports
        self._files = file_store
        self._organization = organization
        self._revenue_risk = revenue_risk
        self._health = health
        self._root_cause = root_cause
        self._campaigns = campaigns
        self._customers = customers
        self._audit = audit
        self._guard = guard
        self._clock = clock

    def generate_report(self, ctx: AuthContext, req: GenerateReportRequest) -> ReportDTO:
        self._guard.require(ctx, Permission.REPORT_GENERATE)
        now = self._clock.now()
        title, pdf_bytes, data_as_of, parameters = self._render(ctx, req, now)

        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            report_id = uuid4()
            file_path = self._files.save_bytes(
                ctx.org_id, "reports", f"{req.report_type.value}_{report_id}.pdf", pdf_bytes
            )
            report = Report(
                id=report_id,
                org_id=ctx.org_id,
                report_type=req.report_type,
                title=title,
                generated_by=ctx.user_id,
                parameters=parameters,
                data_as_of=data_as_of,
                file_path=file_path,
            )
            self._reports(uow.session).add(report)
            self._audit.record_in(
                uow.session,
                org_id=ctx.org_id,
                actor_id=ctx.user_id,
                action=AuditAction.REPORT_GENERATED,
                entity_type="report",
                entity_id=report.id,
                detail={"report_type": req.report_type.value},
            )
            uow.commit()
            return ReportDTO.from_entity(report)

    def list_reports(self, ctx: AuthContext, page: PageRequest) -> Page[ReportDTO]:
        self._guard.require(ctx, Permission.REPORT_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            result = self._reports(uow.session).list_page(ctx.org_id, page)
            return Page(
                items=tuple(ReportDTO.from_entity(r) for r in result.items),
                total=result.total,
                page=result.page,
                page_size=result.page_size,
            )

    def download_report(self, ctx: AuthContext, report_id: UUID) -> bytes:
        self._guard.require(ctx, Permission.REPORT_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            report = self._reports(uow.session).get(ctx.org_id, report_id)
            if report is None:
                raise NotFoundError("Report", str(report_id))
            file_path = report.file_path
        return self._files.read(ctx.org_id, file_path)

    # --- Internals -------------------------------------------------------------

    def _render(self, ctx: AuthContext, req: GenerateReportRequest, now: datetime) -> _RenderResult:
        if req.report_type is ReportType.EXECUTIVE:
            return self._render_executive(ctx, now)
        if req.report_type is ReportType.BOARD:
            return self._render_board(ctx, now)
        if req.report_type is ReportType.CAMPAIGN:
            return self._render_campaign(ctx, req, now)
        return self._render_customer(ctx, req, now)

    def _campaign_summaries(
        self, ctx: AuthContext
    ) -> list[tuple[CampaignDTO, CampaignPerformanceDTO]]:
        page = self._campaigns.list_campaigns(
            ctx, PageRequest(page=1, page_size=_ACTIVE_CAMPAIGN_LIMIT), status=CampaignStatus.ACTIVE
        )
        return [(c, self._campaigns.get_performance(ctx, c.id)) for c in page.items]

    def _render_executive(self, ctx: AuthContext, now: datetime) -> _RenderResult:
        org = self._organization.get_org(ctx)
        revenue_risk = self._revenue_risk.get_latest(ctx)
        health_distribution = self._health.get_distribution(ctx)
        drivers = self._root_cause.get_org_drivers(ctx)
        campaigns = self._campaign_summaries(ctx)
        pdf_bytes = build_executive_report(
            org_name=org.name,
            generated_at=now,
            data_as_of=now,
            revenue_risk=revenue_risk,
            health_distribution=health_distribution,
            drivers=drivers,
            campaigns=campaigns,
        )
        return _TITLES[ReportType.EXECUTIVE], pdf_bytes, now, {}

    def _render_board(self, ctx: AuthContext, now: datetime) -> _RenderResult:
        org = self._organization.get_org(ctx)
        revenue_risk = self._revenue_risk.get_latest(ctx)
        revenue_trend = self._revenue_risk.get_trend(ctx, _TREND_WINDOW_DAYS)
        health_distribution = self._health.get_distribution(ctx)
        drivers = self._root_cause.get_org_drivers(ctx)
        campaigns = self._campaign_summaries(ctx)
        pdf_bytes = build_board_report(
            org_name=org.name,
            generated_at=now,
            data_as_of=now,
            revenue_risk=revenue_risk,
            revenue_trend=revenue_trend,
            health_distribution=health_distribution,
            drivers=drivers,
            campaigns=campaigns,
        )
        return _TITLES[ReportType.BOARD], pdf_bytes, now, {}

    def _render_campaign(
        self, ctx: AuthContext, req: GenerateReportRequest, now: datetime
    ) -> _RenderResult:
        if req.campaign_id is None:
            raise ValidationError("campaign_id is required for a campaign report")
        campaign = self._campaigns.get_campaign(ctx, req.campaign_id)
        performance = self._campaigns.get_performance(ctx, req.campaign_id)
        pdf_bytes = build_campaign_report(
            generated_at=now, data_as_of=now, campaign=campaign, performance=performance
        )
        title = f"{_TITLES[ReportType.CAMPAIGN]}: {campaign.name}"
        return title, pdf_bytes, now, {"campaign_id": str(req.campaign_id)}

    def _render_customer(
        self, ctx: AuthContext, req: GenerateReportRequest, now: datetime
    ) -> _RenderResult:
        if req.customer_id is None:
            raise ValidationError("customer_id is required for a customer report")
        view = self._customers.get_customer_360(ctx, req.customer_id)
        pdf_bytes = build_customer_report(generated_at=now, data_as_of=now, view=view)
        title = f"{_TITLES[ReportType.CUSTOMER]}: {view.profile.name}"
        return title, pdf_bytes, now, {"customer_id": str(req.customer_id)}
