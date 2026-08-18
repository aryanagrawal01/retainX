"""Dependency-injection container (hand-rolled, no framework).

The only place concrete infrastructure meets services (ARCHITECTURE.md
section 13.3). Services are built lazily and cached per container; each
service use case opens its own unit of work.
"""

from __future__ import annotations

from functools import cached_property

from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from retainx.config.settings import Settings, load_settings
from retainx.core.authz import AccessGuard
from retainx.core.time import Clock, SystemClock
from retainx.domain.interfaces.gateways import FileStore
from retainx.features.audit.service import AuditService, AuditWriter
from retainx.features.auth.service import AuthService
from retainx.features.business_rules.service import BusinessRuleService
from retainx.features.campaigns.service import CampaignService
from retainx.features.churn.inference import ChurnScoringService
from retainx.features.churn.service import ChurnService
from retainx.features.clv.service import ClvService
from retainx.features.copilot.gemini_client import GeminiClient
from retainx.features.copilot.service import CopilotService
from retainx.features.customers.service import CustomerService
from retainx.features.feature_engineering.service import FeatureEngineeringService
from retainx.features.health.service import HealthService
from retainx.features.imports.service import ImportService
from retainx.features.metrics.service import MetricsService, MetricsWriter
from retainx.features.notifications.service import NotificationService, NotificationWriter
from retainx.features.organization.service import OrganizationService
from retainx.features.recommendations.service import RecommendationService
from retainx.features.reports.service import ReportService
from retainx.features.revenue_risk.service import RevenueRiskService
from retainx.features.roi.service import RoiSimulatorService
from retainx.features.root_cause.service import RootCauseService
from retainx.features.segmentation.service import SegmentationService
from retainx.features.settings.service import SettingsService
from retainx.infrastructure.db.engine import create_db_engine
from retainx.infrastructure.db.session import SqlAlchemyUnitOfWork, create_session_factory
from retainx.infrastructure.file_store import LocalFileStore
from retainx.infrastructure.repositories import (
    SqlActionCatalogRepository,
    SqlActionEffectivenessRepository,
    SqlAuditLogRepository,
    SqlBusinessRuleRepository,
    SqlCampaignMemberRepository,
    SqlCampaignRepository,
    SqlChurnPredictionRepository,
    SqlClvPredictionRepository,
    SqlClvTrainingDataRepository,
    SqlCustomerRepository,
    SqlCustomerTimelineRepository,
    SqlDataProfileRepository,
    SqlEventRepository,
    SqlFeatureSnapshotRepository,
    SqlFeatureSourceRepository,
    SqlHealthScoreRepository,
    SqlImportJobRepository,
    SqlInvitationRepository,
    SqlMetricEventRepository,
    SqlMlModelRepository,
    SqlNotificationRepository,
    SqlOrganizationRepository,
    SqlOrgSettingsRepository,
    SqlRecommendationRepository,
    SqlReportRepository,
    SqlRevenueRiskSnapshotRepository,
    SqlRoiScenarioRepository,
    SqlSegmentMembershipRepository,
    SqlSegmentRepository,
    SqlSessionRepository,
    SqlTrainingDataRepository,
    SqlUserRepository,
)
from retainx.observability.logging import configure_logging, get_logger


class Container:
    """Process-wide object graph. Build once per process (or Streamlit session)."""

    def __init__(self, settings: Settings | None = None, clock: Clock | None = None) -> None:
        self.settings: Settings = settings if settings is not None else load_settings()
        configure_logging(self.settings)
        self.clock: Clock = clock if clock is not None else SystemClock()
        self.engine: Engine = create_db_engine(self.settings)
        self.session_factory: sessionmaker[Session] = create_session_factory(self.engine)
        get_logger(__name__).info(
            "container_initialized",
            environment=self.settings.environment.value,
            app=self.settings.app_name,
        )

    def unit_of_work(self) -> SqlAlchemyUnitOfWork:
        """New unit of work for one service use case."""
        return SqlAlchemyUnitOfWork(self.session_factory)

    # --- Cross-cutting -------------------------------------------------------

    @cached_property
    def audit_writer(self) -> AuditWriter:
        return AuditWriter(
            uow_factory=self.unit_of_work,
            repo_factory=SqlAuditLogRepository,
            clock=self.clock,
        )

    @cached_property
    def guard(self) -> AccessGuard:
        return AccessGuard(denial_recorder=self.audit_writer.denial_recorder())

    @cached_property
    def notification_writer(self) -> NotificationWriter:
        return NotificationWriter()

    @cached_property
    def metrics_writer(self) -> MetricsWriter:
        return MetricsWriter()

    @cached_property
    def file_store(self) -> FileStore:
        return LocalFileStore(self.settings.data_dir)

    # --- Services ------------------------------------------------------------

    @cached_property
    def auth_service(self) -> AuthService:
        return AuthService(
            uow_factory=self.unit_of_work,
            orgs=SqlOrganizationRepository,
            users=SqlUserRepository,
            sessions=SqlSessionRepository,
            invitations=SqlInvitationRepository,
            audit=self.audit_writer,
            settings=self.settings,
            clock=self.clock,
        )

    @cached_property
    def organization_service(self) -> OrganizationService:
        return OrganizationService(
            uow_factory=self.unit_of_work,
            orgs=SqlOrganizationRepository,
            users=SqlUserRepository,
            sessions=SqlSessionRepository,
            invitations=SqlInvitationRepository,
            audit=self.audit_writer,
            guard=self.guard,
            clock=self.clock,
        )

    @cached_property
    def audit_service(self) -> AuditService:
        return AuditService(
            uow_factory=self.unit_of_work,
            repo_factory=SqlAuditLogRepository,
            guard=self.guard,
        )

    @cached_property
    def import_service(self) -> ImportService:
        return ImportService(
            uow_factory=self.unit_of_work,
            jobs=SqlImportJobRepository,
            profiles=SqlDataProfileRepository,
            customers=SqlCustomerRepository,
            events=SqlEventRepository,
            file_store=self.file_store,
            notifications=SqlNotificationRepository,
            notifier=self.notification_writer,
            metric_events=SqlMetricEventRepository,
            metrics=self.metrics_writer,
            audit=self.audit_writer,
            guard=self.guard,
            settings=self.settings,
            clock=self.clock,
        )

    @cached_property
    def customer_service(self) -> CustomerService:
        return CustomerService(
            uow_factory=self.unit_of_work,
            customers=SqlCustomerRepository,
            guard=self.guard,
            health_scores=SqlHealthScoreRepository,
            churn_predictions=SqlChurnPredictionRepository,
            clv_predictions=SqlClvPredictionRepository,
            timeline=SqlCustomerTimelineRepository,
            recommendations=SqlRecommendationRepository,
            catalog=SqlActionCatalogRepository,
            campaigns=SqlCampaignRepository,
            campaign_members=SqlCampaignMemberRepository,
        )

    @cached_property
    def feature_service(self) -> FeatureEngineeringService:
        return FeatureEngineeringService(
            uow_factory=self.unit_of_work,
            source=SqlFeatureSourceRepository,
            snapshots=SqlFeatureSnapshotRepository,
            customers=SqlCustomerRepository,
            audit=self.audit_writer,
            guard=self.guard,
            clock=self.clock,
        )

    @cached_property
    def settings_service(self) -> SettingsService:
        return SettingsService(
            uow_factory=self.unit_of_work,
            settings=SqlOrgSettingsRepository,
            audit=self.audit_writer,
            guard=self.guard,
        )

    @cached_property
    def health_service(self) -> HealthService:
        return HealthService(
            uow_factory=self.unit_of_work,
            snapshots=SqlFeatureSnapshotRepository,
            scores=SqlHealthScoreRepository,
            settings=SqlOrgSettingsRepository,
            customers=SqlCustomerRepository,
            audit=self.audit_writer,
            guard=self.guard,
            clock=self.clock,
        )

    @cached_property
    def segmentation_service(self) -> SegmentationService:
        return SegmentationService(
            uow_factory=self.unit_of_work,
            snapshots=SqlFeatureSnapshotRepository,
            segments=SqlSegmentRepository,
            memberships=SqlSegmentMembershipRepository,
            customers=SqlCustomerRepository,
            audit=self.audit_writer,
            guard=self.guard,
            clock=self.clock,
        )

    @cached_property
    def churn_service(self) -> ChurnService:
        return ChurnService(
            uow_factory=self.unit_of_work,
            training_data=SqlTrainingDataRepository,
            models=SqlMlModelRepository,
            file_store=self.file_store,
            users=SqlUserRepository,
            notifications=SqlNotificationRepository,
            notifier=self.notification_writer,
            audit=self.audit_writer,
            guard=self.guard,
            clock=self.clock,
        )

    @cached_property
    def churn_scoring_service(self) -> ChurnScoringService:
        return ChurnScoringService(
            uow_factory=self.unit_of_work,
            models=SqlMlModelRepository,
            predictions=SqlChurnPredictionRepository,
            snapshots=SqlFeatureSnapshotRepository,
            customers=SqlCustomerRepository,
            file_store=self.file_store,
            metric_events=SqlMetricEventRepository,
            metrics=self.metrics_writer,
            audit=self.audit_writer,
            guard=self.guard,
            clock=self.clock,
        )

    @cached_property
    def root_cause_service(self) -> RootCauseService:
        return RootCauseService(
            uow_factory=self.unit_of_work,
            predictions=SqlChurnPredictionRepository,
            customers=SqlCustomerRepository,
            guard=self.guard,
        )

    @cached_property
    def clv_service(self) -> ClvService:
        return ClvService(
            uow_factory=self.unit_of_work,
            training_data=SqlClvTrainingDataRepository,
            models=SqlMlModelRepository,
            predictions=SqlClvPredictionRepository,
            churn_predictions=SqlChurnPredictionRepository,
            snapshots=SqlFeatureSnapshotRepository,
            customers=SqlCustomerRepository,
            file_store=self.file_store,
            audit=self.audit_writer,
            guard=self.guard,
            clock=self.clock,
        )

    @cached_property
    def revenue_risk_service(self) -> RevenueRiskService:
        return RevenueRiskService(
            uow_factory=self.unit_of_work,
            churn_predictions=SqlChurnPredictionRepository,
            customers=SqlCustomerRepository,
            memberships=SqlSegmentMembershipRepository,
            snapshots=SqlRevenueRiskSnapshotRepository,
            users=SqlUserRepository,
            notifications=SqlNotificationRepository,
            notifier=self.notification_writer,
            audit=self.audit_writer,
            guard=self.guard,
            clock=self.clock,
        )

    @cached_property
    def business_rule_service(self) -> BusinessRuleService:
        return BusinessRuleService(
            uow_factory=self.unit_of_work,
            rules=SqlBusinessRuleRepository,
            audit=self.audit_writer,
            guard=self.guard,
        )

    @cached_property
    def recommendation_service(self) -> RecommendationService:
        return RecommendationService(
            uow_factory=self.unit_of_work,
            churn_predictions=SqlChurnPredictionRepository,
            clv_predictions=SqlClvPredictionRepository,
            customers=SqlCustomerRepository,
            memberships=SqlSegmentMembershipRepository,
            catalog=SqlActionCatalogRepository,
            rules=SqlBusinessRuleRepository,
            effectiveness=SqlActionEffectivenessRepository,
            recommendations=SqlRecommendationRepository,
            metric_events=SqlMetricEventRepository,
            metrics=self.metrics_writer,
            audit=self.audit_writer,
            guard=self.guard,
            clock=self.clock,
        )

    @cached_property
    def campaign_service(self) -> CampaignService:
        return CampaignService(
            uow_factory=self.unit_of_work,
            campaigns=SqlCampaignRepository,
            members=SqlCampaignMemberRepository,
            customers=SqlCustomerRepository,
            churn_predictions=SqlChurnPredictionRepository,
            catalog=SqlActionCatalogRepository,
            effectiveness=SqlActionEffectivenessRepository,
            memberships=SqlSegmentMembershipRepository,
            users=SqlUserRepository,
            notifications=SqlNotificationRepository,
            notifier=self.notification_writer,
            audit=self.audit_writer,
            guard=self.guard,
            clock=self.clock,
        )

    @cached_property
    def roi_simulator_service(self) -> RoiSimulatorService:
        return RoiSimulatorService(
            uow_factory=self.unit_of_work,
            scenarios=SqlRoiScenarioRepository,
            campaigns=SqlCampaignRepository,
            customers=SqlCustomerRepository,
            churn_predictions=SqlChurnPredictionRepository,
            catalog=SqlActionCatalogRepository,
            effectiveness=SqlActionEffectivenessRepository,
            audit=self.audit_writer,
            guard=self.guard,
            clock=self.clock,
        )

    @cached_property
    def gemini_client(self) -> GeminiClient | None:
        """``None`` when no API key is configured — Copilot then falls back
        to its existing deterministic keyword-matched behavior unchanged."""
        if self.settings.gemini_api_key is None:
            return None
        return GeminiClient(
            api_key=self.settings.gemini_api_key.get_secret_value(),
            model=self.settings.gemini_model,
        )

    @cached_property
    def copilot_service(self) -> CopilotService:
        return CopilotService(
            uow_factory=self.unit_of_work,
            revenue_risk=self.revenue_risk_service,
            root_cause=self.root_cause_service,
            segmentation=self.segmentation_service,
            campaigns=self.campaign_service,
            health=self.health_service,
            clv=self.clv_service,
            churn=self.churn_scoring_service,
            customers=self.customer_service,
            metric_events=SqlMetricEventRepository,
            metrics=self.metrics_writer,
            guard=self.guard,
            clock=self.clock,
            gemini=self.gemini_client,
        )

    @cached_property
    def report_service(self) -> ReportService:
        return ReportService(
            uow_factory=self.unit_of_work,
            reports=SqlReportRepository,
            file_store=self.file_store,
            organization=self.organization_service,
            revenue_risk=self.revenue_risk_service,
            health=self.health_service,
            root_cause=self.root_cause_service,
            campaigns=self.campaign_service,
            customers=self.customer_service,
            audit=self.audit_writer,
            guard=self.guard,
            clock=self.clock,
        )

    @cached_property
    def notification_service(self) -> NotificationService:
        return NotificationService(
            uow_factory=self.unit_of_work,
            notifications=SqlNotificationRepository,
            guard=self.guard,
            clock=self.clock,
        )

    @cached_property
    def metrics_service(self) -> MetricsService:
        return MetricsService(
            uow_factory=self.unit_of_work,
            events=SqlMetricEventRepository,
            guard=self.guard,
            clock=self.clock,
        )

    def shutdown(self) -> None:
        """Release pooled connections. Idempotent."""
        self.engine.dispose()
