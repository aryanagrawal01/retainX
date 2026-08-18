"""Fully-faked service graph for unit tests: real services + in-memory repos.

Mirrors the container's wiring exactly, minus the database.
"""

from __future__ import annotations

from uuid import uuid4

from retainx.core.auth_context import AuthContext
from retainx.core.authz import AccessGuard
from retainx.core.time import FixedClock
from retainx.domain.entities import Organization, User
from retainx.domain.enums import Role
from retainx.features.audit.service import AuditService, AuditWriter
from retainx.features.auth.schemas import AuthResult, RegisterOrgRequest
from retainx.features.auth.service import AuthService
from retainx.features.business_rules.service import BusinessRuleService
from retainx.features.campaigns.service import CampaignService
from retainx.features.churn.inference import ChurnScoringService
from retainx.features.churn.service import ChurnService
from retainx.features.clv.service import ClvService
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
from tests.conftest import SettingsFactory
from tests.factories import FIXED_NOW, KNOWN_PASSWORD, make_org, make_user, unique_email
from tests.fakes import (
    FakeUowFactory,
    InMemoryAuditLogRepository,
    InMemoryInvitationRepository,
    InMemoryOrganizationRepository,
    InMemorySessionRepository,
    InMemoryUserRepository,
)
from tests.fakes_action import (
    InMemoryActionCatalogRepository,
    InMemoryActionEffectivenessRepository,
    InMemoryBusinessRuleRepository,
    InMemoryRecommendationRepository,
)
from tests.fakes_campaigns import InMemoryCampaignMemberRepository, InMemoryCampaignRepository
from tests.fakes_churn import (
    InMemoryChurnPredictionRepository,
    InMemoryMlModelRepository,
    InMemoryTrainingDataRepository,
)
from tests.fakes_clv import InMemoryClvPredictionRepository, InMemoryClvTrainingDataRepository
from tests.fakes_features import (
    InMemoryFeatureSnapshotRepository,
    InMemoryFeatureSourceRepository,
)
from tests.fakes_health import (
    InMemoryHealthScoreRepository,
    InMemoryOrgSettingsRepository,
)
from tests.fakes_imports import (
    InMemoryCustomerRepository,
    InMemoryDataProfileRepository,
    InMemoryEventRepository,
    InMemoryFileStore,
    InMemoryImportJobRepository,
)
from tests.fakes_platform import (
    InMemoryMetricEventRepository,
    InMemoryNotificationRepository,
    InMemoryReportRepository,
)
from tests.fakes_risk import InMemoryRevenueRiskSnapshotRepository
from tests.fakes_roi import InMemoryRoiScenarioRepository
from tests.fakes_segments import (
    InMemorySegmentMembershipRepository,
    InMemorySegmentRepository,
)
from tests.fakes_timeline import InMemoryCustomerTimelineRepository


class Harness:
    def __init__(self) -> None:
        # Set by tests that need to reference the org they seeded last
        # (e.g. the RBAC matrix suite's per-case data setup).
        self.last_org: Organization | None = None
        self.clock = FixedClock(FIXED_NOW)
        self.settings = SettingsFactory.build()
        self.uow_factory = FakeUowFactory()
        self.orgs = InMemoryOrganizationRepository()
        self.users = InMemoryUserRepository()
        self.sessions = InMemorySessionRepository()
        self.invitations = InMemoryInvitationRepository()
        self.audit_repo = InMemoryAuditLogRepository()

        self.audit = AuditWriter(
            uow_factory=self.uow_factory,
            repo_factory=lambda _session: self.audit_repo,
            clock=self.clock,
        )
        self.guard = AccessGuard(denial_recorder=self.audit.denial_recorder())
        self.metrics_writer = MetricsWriter()
        self.metric_events = InMemoryMetricEventRepository()
        self.reports = InMemoryReportRepository()
        self.notifications = InMemoryNotificationRepository()
        self.notification_writer = NotificationWriter()
        self.auth = AuthService(
            uow_factory=self.uow_factory,
            orgs=lambda _s: self.orgs,
            users=lambda _s: self.users,
            sessions=lambda _s: self.sessions,
            invitations=lambda _s: self.invitations,
            audit=self.audit,
            settings=self.settings,
            clock=self.clock,
        )
        self.org_service = OrganizationService(
            uow_factory=self.uow_factory,
            orgs=lambda _s: self.orgs,
            users=lambda _s: self.users,
            sessions=lambda _s: self.sessions,
            invitations=lambda _s: self.invitations,
            audit=self.audit,
            guard=self.guard,
            clock=self.clock,
        )
        self.audit_service = AuditService(
            uow_factory=self.uow_factory,
            repo_factory=lambda _s: self.audit_repo,
            guard=self.guard,
        )

        # M3 customer/import graph.
        self.customers = InMemoryCustomerRepository()
        self.events = InMemoryEventRepository()
        self.jobs = InMemoryImportJobRepository()
        self.profiles = InMemoryDataProfileRepository()
        self.file_store = InMemoryFileStore()
        self.import_service = ImportService(
            uow_factory=self.uow_factory,
            jobs=lambda _s: self.jobs,
            profiles=lambda _s: self.profiles,
            customers=lambda _s: self.customers,
            events=lambda _s: self.events,
            file_store=self.file_store,
            notifications=lambda _s: self.notifications,
            notifier=self.notification_writer,
            metric_events=lambda _s: self.metric_events,
            metrics=self.metrics_writer,
            audit=self.audit,
            guard=self.guard,
            settings=self.settings,
            clock=self.clock,
        )
        self.customer_timeline = InMemoryCustomerTimelineRepository()
        self.customer_service = CustomerService(
            uow_factory=self.uow_factory,
            customers=lambda _s: self.customers,
            guard=self.guard,
            health_scores=lambda _s: self.health_scores,
            churn_predictions=lambda _s: self.churn_predictions,
            clv_predictions=lambda _s: self.clv_predictions,
            timeline=lambda _s: self.customer_timeline,
            recommendations=lambda _s: self.recommendations,
            catalog=lambda _s: self.action_catalog,
            campaigns=lambda _s: self.campaigns,
            campaign_members=lambda _s: self.campaign_members,
        )

        # M4 feature-engineering graph.
        self.feature_source = InMemoryFeatureSourceRepository()
        self.feature_snapshots = InMemoryFeatureSnapshotRepository()
        self.feature_service = FeatureEngineeringService(
            uow_factory=self.uow_factory,
            source=lambda _s: self.feature_source,
            snapshots=lambda _s: self.feature_snapshots,
            customers=lambda _s: self.customers,
            audit=self.audit,
            guard=self.guard,
            clock=self.clock,
        )

        # M5 health + settings graph.
        self.health_scores = InMemoryHealthScoreRepository()
        self.org_settings = InMemoryOrgSettingsRepository()
        self.settings_service = SettingsService(
            uow_factory=self.uow_factory,
            settings=lambda _s: self.org_settings,
            audit=self.audit,
            guard=self.guard,
        )
        self.health_service = HealthService(
            uow_factory=self.uow_factory,
            snapshots=lambda _s: self.feature_snapshots,
            scores=lambda _s: self.health_scores,
            settings=lambda _s: self.org_settings,
            customers=lambda _s: self.customers,
            audit=self.audit,
            guard=self.guard,
            clock=self.clock,
        )

        # M6 segmentation graph.
        self.segments = InMemorySegmentRepository()
        self.segment_memberships = InMemorySegmentMembershipRepository(self.segments)
        self.segmentation_service = SegmentationService(
            uow_factory=self.uow_factory,
            snapshots=lambda _s: self.feature_snapshots,
            segments=lambda _s: self.segments,
            memberships=lambda _s: self.segment_memberships,
            customers=lambda _s: self.customers,
            audit=self.audit,
            guard=self.guard,
            clock=self.clock,
        )

        # M7 churn training / model registry graph.
        self.ml_models = InMemoryMlModelRepository()
        self.training_data = InMemoryTrainingDataRepository(self.feature_snapshots, self.customers)
        self.churn_service = ChurnService(
            uow_factory=self.uow_factory,
            training_data=lambda _s: self.training_data,
            models=lambda _s: self.ml_models,
            file_store=self.file_store,
            users=lambda _s: self.users,
            notifications=lambda _s: self.notifications,
            notifier=self.notification_writer,
            audit=self.audit,
            guard=self.guard,
            clock=self.clock,
            min_rows=40,
            min_positives=8,
        )

        # M8 churn scoring / predictions graph.
        self.churn_predictions = InMemoryChurnPredictionRepository()
        self.churn_scoring_service = ChurnScoringService(
            uow_factory=self.uow_factory,
            models=lambda _s: self.ml_models,
            predictions=lambda _s: self.churn_predictions,
            snapshots=lambda _s: self.feature_snapshots,
            customers=lambda _s: self.customers,
            file_store=self.file_store,
            metric_events=lambda _s: self.metric_events,
            metrics=self.metrics_writer,
            audit=self.audit,
            guard=self.guard,
            clock=self.clock,
        )

        # M9 root cause / CLV / revenue-at-risk graph.
        self.root_cause_service = RootCauseService(
            uow_factory=self.uow_factory,
            predictions=lambda _s: self.churn_predictions,
            customers=lambda _s: self.customers,
            guard=self.guard,
        )
        self.clv_training_data = InMemoryClvTrainingDataRepository(self.feature_snapshots)
        self.clv_predictions = InMemoryClvPredictionRepository()
        self.clv_service = ClvService(
            uow_factory=self.uow_factory,
            training_data=lambda _s: self.clv_training_data,
            models=lambda _s: self.ml_models,
            predictions=lambda _s: self.clv_predictions,
            churn_predictions=lambda _s: self.churn_predictions,
            snapshots=lambda _s: self.feature_snapshots,
            customers=lambda _s: self.customers,
            file_store=self.file_store,
            audit=self.audit,
            guard=self.guard,
            clock=self.clock,
            min_rows=40,
        )
        self.revenue_risk_snapshots = InMemoryRevenueRiskSnapshotRepository()
        self.revenue_risk_service = RevenueRiskService(
            uow_factory=self.uow_factory,
            churn_predictions=lambda _s: self.churn_predictions,
            customers=lambda _s: self.customers,
            memberships=lambda _s: self.segment_memberships,
            snapshots=lambda _s: self.revenue_risk_snapshots,
            users=lambda _s: self.users,
            notifications=lambda _s: self.notifications,
            notifier=self.notification_writer,
            audit=self.audit,
            guard=self.guard,
            clock=self.clock,
        )

        # M10 recommendation / business rules graph.
        self.action_catalog = InMemoryActionCatalogRepository()
        self.business_rules = InMemoryBusinessRuleRepository()
        self.action_effectiveness = InMemoryActionEffectivenessRepository()
        self.recommendations = InMemoryRecommendationRepository()
        self.business_rule_service = BusinessRuleService(
            uow_factory=self.uow_factory,
            rules=lambda _s: self.business_rules,
            audit=self.audit,
            guard=self.guard,
        )
        self.recommendation_service = RecommendationService(
            uow_factory=self.uow_factory,
            churn_predictions=lambda _s: self.churn_predictions,
            clv_predictions=lambda _s: self.clv_predictions,
            customers=lambda _s: self.customers,
            memberships=lambda _s: self.segment_memberships,
            catalog=lambda _s: self.action_catalog,
            rules=lambda _s: self.business_rules,
            effectiveness=lambda _s: self.action_effectiveness,
            recommendations=lambda _s: self.recommendations,
            metric_events=lambda _s: self.metric_events,
            metrics=self.metrics_writer,
            audit=self.audit,
            guard=self.guard,
            clock=self.clock,
        )

        # M11 campaigns / closed-loop graph.
        self.campaigns = InMemoryCampaignRepository()
        self.campaign_members = InMemoryCampaignMemberRepository()
        self.campaign_service = CampaignService(
            uow_factory=self.uow_factory,
            campaigns=lambda _s: self.campaigns,
            members=lambda _s: self.campaign_members,
            customers=lambda _s: self.customers,
            churn_predictions=lambda _s: self.churn_predictions,
            catalog=lambda _s: self.action_catalog,
            effectiveness=lambda _s: self.action_effectiveness,
            memberships=lambda _s: self.segment_memberships,
            users=lambda _s: self.users,
            notifications=lambda _s: self.notifications,
            notifier=self.notification_writer,
            audit=self.audit,
            guard=self.guard,
            clock=self.clock,
        )

        # M12 ROI simulator graph.
        self.roi_scenarios = InMemoryRoiScenarioRepository()
        self.roi_simulator_service = RoiSimulatorService(
            uow_factory=self.uow_factory,
            scenarios=lambda _s: self.roi_scenarios,
            campaigns=lambda _s: self.campaigns,
            customers=lambda _s: self.customers,
            churn_predictions=lambda _s: self.churn_predictions,
            catalog=lambda _s: self.action_catalog,
            effectiveness=lambda _s: self.action_effectiveness,
            audit=self.audit,
            guard=self.guard,
            clock=self.clock,
        )

        # M14 copilot graph.
        self.copilot_service = CopilotService(
            uow_factory=self.uow_factory,
            revenue_risk=self.revenue_risk_service,
            root_cause=self.root_cause_service,
            segmentation=self.segmentation_service,
            campaigns=self.campaign_service,
            health=self.health_service,
            clv=self.clv_service,
            churn=self.churn_scoring_service,
            customers=self.customer_service,
            metric_events=lambda _s: self.metric_events,
            metrics=self.metrics_writer,
            guard=self.guard,
            clock=self.clock,
        )

        # M15 notifications / reports / metrics graph.
        self.notification_service = NotificationService(
            uow_factory=self.uow_factory,
            notifications=lambda _s: self.notifications,
            guard=self.guard,
            clock=self.clock,
        )
        self.metrics_service = MetricsService(
            uow_factory=self.uow_factory,
            events=lambda _s: self.metric_events,
            guard=self.guard,
            clock=self.clock,
        )
        self.report_service = ReportService(
            uow_factory=self.uow_factory,
            reports=lambda _s: self.reports,
            file_store=self.file_store,
            organization=self.org_service,
            revenue_risk=self.revenue_risk_service,
            health=self.health_service,
            root_cause=self.root_cause_service,
            campaigns=self.campaign_service,
            customers=self.customer_service,
            audit=self.audit,
            guard=self.guard,
            clock=self.clock,
        )

    # --- Conveniences --------------------------------------------------------

    def register(
        self,
        email: str | None = None,
        org_name: str = "Acme Corp",
        password: str = KNOWN_PASSWORD,
    ) -> AuthResult:
        return self.auth.register_organization(
            RegisterOrgRequest(
                organization_name=org_name,
                email=email or unique_email(),
                password=password,
                full_name="First Admin",
            )
        )

    def seed_org(self) -> Organization:
        org = make_org()
        self.orgs.add(org)
        self.last_org = org
        return org

    def seed_member(self, org: Organization, role: Role = Role.ANALYST) -> User:
        user = make_user(org.id, role=role)
        self.users.add(user)
        return user

    def ctx_for(self, user: User) -> AuthContext:
        """Direct context; guard checks need no live session row."""
        return AuthContext(user_id=user.id, org_id=user.org_id, role=user.role, session_id=uuid4())
