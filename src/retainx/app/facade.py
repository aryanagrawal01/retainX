"""Application facade: the single entry point the UI is allowed to import.

Streamlit pages call typed facade methods and receive DTOs/dataclasses —
never ORM entities, sessions, or repositories (ARCHITECTURE.md section 11.1).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

import retainx
from retainx.app.container import Container
from retainx.core.auth_context import AuthContext
from retainx.core.pagination import Page, PageRequest
from retainx.domain.enums import (
    CampaignOutcome,
    CampaignStatus,
    Environment,
    ImportEntityType,
    ModelType,
    RiskBand,
    Role,
    SegmentScheme,
)
from retainx.domain.read_models import CustomerFilter
from retainx.features.audit.schemas import AuditLogDTO
from retainx.features.auth.schemas import (
    AcceptInviteRequest,
    AuthResult,
    ChangePasswordRequest,
    LoginRequest,
    RegisterOrgRequest,
    UserDTO,
)
from retainx.features.business_rules.schemas import (
    BusinessRuleDTO,
    CreateRuleRequest,
    UpdateRuleRequest,
)
from retainx.features.campaigns.schemas import (
    CampaignDTO,
    CampaignMemberDTO,
    CampaignPerformanceDTO,
    CreateCampaignRequest,
)
from retainx.features.churn.schemas import (
    ChurnPredictionDTO,
    ModelDTO,
    PredictionSummaryDTO,
    ScoringRunDTO,
    TrainRequest,
)
from retainx.features.clv.schemas import (
    ClvModelDTO,
    ClvPredictionDTO,
    ClvRankingDTO,
    ClvRunResultDTO,
    ClvTrainRequest,
)
from retainx.features.copilot.schemas import CopilotAnswerDTO, SupportedQuestionDTO
from retainx.features.customers.schemas import (
    Customer360DTO,
    CustomerDTO,
    CustomerStatsDTO,
    CustomerSummaryDTO,
)
from retainx.features.feature_engineering.schemas import (
    BackfillResultDTO,
    CustomerFeaturesDTO,
    FeatureDefinitionDTO,
    FeatureRunResultDTO,
)
from retainx.features.feature_engineering.service import (
    DEFAULT_HORIZON_DAYS,
    DEFAULT_LOOKBACK_DAYS,
    DEFAULT_STRIDE_DAYS,
)
from retainx.features.health.schemas import (
    HealthDistributionDTO,
    HealthPointDTO,
    HealthRunResultDTO,
    HealthScoreDTO,
)
from retainx.features.imports.schemas import (
    DataProfileDTO,
    ImportJobDTO,
    ImportPreviewDTO,
    ValidationReportDTO,
)
from retainx.features.metrics.schemas import SystemHealthDTO
from retainx.features.notifications.schemas import NotificationDTO
from retainx.features.organization.schemas import (
    InvitationDTO,
    InviteUserRequest,
    OrganizationDTO,
    UpdateOrgRequest,
)
from retainx.features.recommendations.schemas import RecommendationDTO, RecommendationRunDTO
from retainx.features.reports.schemas import GenerateReportRequest, ReportDTO
from retainx.features.revenue_risk.schemas import AtRiskDollarDTO, RevenueRiskDTO
from retainx.features.roi.schemas import (
    ScenarioComparisonDTO,
    ScenarioDTO,
    ScenarioRequest,
    ScenarioResultDTO,
)
from retainx.features.root_cause.schemas import CustomerRootCauseDTO, DriverAggregateDTO
from retainx.features.segmentation.schemas import (
    CustomerSegmentsDTO,
    SegmentDTO,
    SegmentRunResultDTO,
    SegmentSchemeStatsDTO,
)
from retainx.features.settings.schemas import OrgSettingsDTO, UpdateHealthSettingsRequest
from retainx.observability.health import ReadinessReport, readiness


@dataclass(frozen=True, slots=True)
class AppInfo:
    """Static facts about this running instance, for the UI shell."""

    name: str
    version: str
    environment: Environment


class AppFacade:
    """Facade over the service layer. Grows one surface per milestone."""

    def __init__(self, container: Container) -> None:
        self._container = container

    @property
    def info(self) -> AppInfo:
        settings = self._container.settings
        return AppInfo(
            name=settings.app_name,
            version=retainx.__version__,
            environment=settings.environment,
        )

    def system_health(self) -> ReadinessReport:
        """Live readiness of this instance (database, migrations)."""
        return readiness(self._container.engine, self._container.settings.alembic_ini)

    # --- Authentication ------------------------------------------------------

    def register_organization(self, req: RegisterOrgRequest) -> AuthResult:
        return self._container.auth_service.register_organization(req)

    def login(self, req: LoginRequest) -> AuthResult:
        return self._container.auth_service.login(req)

    def logout(self, ctx: AuthContext) -> None:
        self._container.auth_service.logout(ctx)

    def verify_session(self, token: str) -> AuthContext:
        return self._container.auth_service.verify_session(token)

    def change_password(self, ctx: AuthContext, req: ChangePasswordRequest) -> None:
        self._container.auth_service.change_password(ctx, req)

    def accept_invitation(self, req: AcceptInviteRequest) -> AuthResult:
        return self._container.auth_service.accept_invitation(req)

    # --- Organization management --------------------------------------------

    def get_org(self, ctx: AuthContext) -> OrganizationDTO:
        return self._container.organization_service.get_org(ctx)

    def update_org(self, ctx: AuthContext, req: UpdateOrgRequest) -> OrganizationDTO:
        return self._container.organization_service.update_org(ctx, req)

    def list_users(self, ctx: AuthContext, page: PageRequest) -> Page[UserDTO]:
        return self._container.organization_service.list_users(ctx, page)

    def invite_user(self, ctx: AuthContext, req: InviteUserRequest) -> InvitationDTO:
        return self._container.organization_service.invite_user(ctx, req)

    def set_user_role(self, ctx: AuthContext, user_id: UUID, role: Role) -> UserDTO:
        return self._container.organization_service.set_user_role(ctx, user_id, role)

    def deactivate_user(self, ctx: AuthContext, user_id: UUID) -> None:
        self._container.organization_service.deactivate_user(ctx, user_id)

    # --- Audit ---------------------------------------------------------------

    def list_audit_logs(
        self, ctx: AuthContext, page: PageRequest, action: str | None = None
    ) -> Page[AuditLogDTO]:
        return self._container.audit_service.list_page(ctx, page, action)

    # --- Imports -------------------------------------------------------------

    def preview_import(
        self, ctx: AuthContext, entity_type: ImportEntityType, filename: str, content: bytes
    ) -> ImportPreviewDTO:
        return self._container.import_service.preview(ctx, entity_type, filename, content)

    def create_import_job(
        self,
        ctx: AuthContext,
        entity_type: ImportEntityType,
        filename: str,
        content: bytes,
        mapping: dict[str, str],
    ) -> ImportJobDTO:
        return self._container.import_service.create_import_job(
            ctx, entity_type, filename, content, mapping
        )

    def validate_import_job(self, ctx: AuthContext, job_id: UUID) -> ValidationReportDTO:
        return self._container.import_service.validate_job(ctx, job_id)

    def execute_import_job(self, ctx: AuthContext, job_id: UUID) -> ImportJobDTO:
        return self._container.import_service.execute_job(ctx, job_id)

    def get_import_job(self, ctx: AuthContext, job_id: UUID) -> ImportJobDTO:
        return self._container.import_service.get_job(ctx, job_id)

    def list_import_jobs(self, ctx: AuthContext, page: PageRequest) -> Page[ImportJobDTO]:
        return self._container.import_service.list_jobs(ctx, page)

    def get_data_profile(self, ctx: AuthContext, job_id: UUID) -> DataProfileDTO:
        return self._container.import_service.get_profile(ctx, job_id)

    def download_error_report(self, ctx: AuthContext, job_id: UUID) -> bytes:
        return self._container.import_service.download_error_report(ctx, job_id)

    # --- Customers -----------------------------------------------------------

    def list_customers(
        self, ctx: AuthContext, filter_: CustomerFilter, page: PageRequest
    ) -> Page[CustomerSummaryDTO]:
        return self._container.customer_service.list_customers(ctx, filter_, page)

    def get_customer(self, ctx: AuthContext, customer_id: UUID) -> CustomerDTO:
        return self._container.customer_service.get_customer(ctx, customer_id)

    def customer_stats(self, ctx: AuthContext) -> CustomerStatsDTO:
        return self._container.customer_service.stats(ctx)

    def get_customer_360(self, ctx: AuthContext, customer_id: UUID) -> Customer360DTO:
        return self._container.customer_service.get_customer_360(ctx, customer_id)

    # --- Feature engineering -------------------------------------------------

    def list_feature_definitions(self, ctx: AuthContext) -> list[FeatureDefinitionDTO]:
        return self._container.feature_service.list_definitions(ctx)

    def compute_features(self, ctx: AuthContext) -> FeatureRunResultDTO:
        return self._container.feature_service.compute_features(ctx)

    def backfill_training_snapshots(
        self,
        ctx: AuthContext,
        horizon_days: int = DEFAULT_HORIZON_DAYS,
        stride_days: int = DEFAULT_STRIDE_DAYS,
        lookback_days: int = DEFAULT_LOOKBACK_DAYS,
    ) -> BackfillResultDTO:
        """Populate historical feature snapshots so churn training has labelled
        rows. Explicit operator action — never part of ``compute_features``."""
        return self._container.feature_service.backfill_training_snapshots(
            ctx,
            horizon_days=horizon_days,
            stride_days=stride_days,
            lookback_days=lookback_days,
        )

    def get_customer_features(self, ctx: AuthContext, customer_id: UUID) -> CustomerFeaturesDTO:
        return self._container.feature_service.get_customer_features(ctx, customer_id)

    def latest_feature_run_at(self, ctx: AuthContext) -> datetime | None:
        return self._container.feature_service.latest_run_at(ctx)

    # --- Health --------------------------------------------------------------

    def run_health_scoring(self, ctx: AuthContext) -> HealthRunResultDTO:
        return self._container.health_service.run_scoring(ctx)

    def get_health_distribution(self, ctx: AuthContext) -> HealthDistributionDTO:
        return self._container.health_service.get_distribution(ctx)

    def get_customer_health(self, ctx: AuthContext, customer_id: UUID) -> HealthScoreDTO:
        return self._container.health_service.get_customer_health(ctx, customer_id)

    def get_health_history(self, ctx: AuthContext, customer_id: UUID) -> list[HealthPointDTO]:
        return self._container.health_service.get_history(ctx, customer_id)

    # --- Segmentation --------------------------------------------------------

    def run_rfm_segmentation(self, ctx: AuthContext) -> SegmentRunResultDTO:
        return self._container.segmentation_service.run_rfm(ctx)

    def run_value_segmentation(self, ctx: AuthContext) -> SegmentRunResultDTO:
        return self._container.segmentation_service.run_value_tiers(ctx)

    def run_behavioral_segmentation(self, ctx: AuthContext) -> SegmentRunResultDTO:
        return self._container.segmentation_service.run_clustering(ctx)

    def list_segments(self, ctx: AuthContext, scheme: SegmentScheme) -> list[SegmentDTO]:
        return self._container.segmentation_service.list_segments(ctx, scheme)

    def get_segment_stats(self, ctx: AuthContext, scheme: SegmentScheme) -> SegmentSchemeStatsDTO:
        return self._container.segmentation_service.get_scheme_stats(ctx, scheme)

    def get_customer_segments(self, ctx: AuthContext, customer_id: UUID) -> CustomerSegmentsDTO:
        return self._container.segmentation_service.get_customer_segments(ctx, customer_id)

    # --- Churn models (training) ---------------------------------------------

    def train_churn_model(self, ctx: AuthContext, req: TrainRequest) -> ModelDTO:
        return self._container.churn_service.train_model(ctx, req)

    def promote_model(self, ctx: AuthContext, model_id: UUID) -> ModelDTO:
        return self._container.churn_service.promote_model(ctx, model_id)

    def list_models(
        self, ctx: AuthContext, model_type: ModelType = ModelType.CHURN
    ) -> list[ModelDTO]:
        return self._container.churn_service.list_models(ctx, model_type)

    def get_model(self, ctx: AuthContext, model_id: UUID) -> ModelDTO:
        return self._container.churn_service.get_model(ctx, model_id)

    # --- Churn predictions (scoring) -----------------------------------------

    def score_all_customers(self, ctx: AuthContext) -> ScoringRunDTO:
        return self._container.churn_scoring_service.score_all(ctx)

    def score_customer(self, ctx: AuthContext, customer_id: UUID) -> ChurnPredictionDTO:
        return self._container.churn_scoring_service.score_customer(ctx, customer_id)

    def get_latest_prediction(
        self, ctx: AuthContext, customer_id: UUID
    ) -> ChurnPredictionDTO | None:
        return self._container.churn_scoring_service.get_latest_prediction(ctx, customer_id)

    def get_prediction_history(
        self, ctx: AuthContext, customer_id: UUID
    ) -> list[ChurnPredictionDTO]:
        return self._container.churn_scoring_service.get_prediction_history(ctx, customer_id)

    def get_prediction_summary(self, ctx: AuthContext) -> PredictionSummaryDTO:
        return self._container.churn_scoring_service.get_summary(ctx)

    # --- Root cause (M9) -------------------------------------------------------

    def get_customer_root_cause(
        self, ctx: AuthContext, customer_id: UUID
    ) -> CustomerRootCauseDTO | None:
        return self._container.root_cause_service.get_customer_causes(ctx, customer_id)

    def get_org_drivers(
        self, ctx: AuthContext, risk_band: RiskBand | None = None
    ) -> list[DriverAggregateDTO]:
        return self._container.root_cause_service.get_org_drivers(ctx, risk_band)

    # --- CLV (M9) ----------------------------------------------------------

    def train_clv_model(self, ctx: AuthContext, req: ClvTrainRequest) -> ClvModelDTO:
        return self._container.clv_service.train_model(ctx, req)

    def promote_clv_model(self, ctx: AuthContext, model_id: UUID) -> ClvModelDTO:
        return self._container.clv_service.promote_model(ctx, model_id)

    def list_clv_models(self, ctx: AuthContext) -> list[ClvModelDTO]:
        return self._container.clv_service.list_models(ctx)

    def predict_all_clv(self, ctx: AuthContext) -> ClvRunResultDTO:
        return self._container.clv_service.predict_all(ctx)

    def get_clv(self, ctx: AuthContext, customer_id: UUID) -> ClvPredictionDTO | None:
        return self._container.clv_service.get_clv(ctx, customer_id)

    def get_top_clv_customers(self, ctx: AuthContext, limit: int = 20) -> list[ClvRankingDTO]:
        return self._container.clv_service.get_top_by_retention_value(ctx, limit)

    # --- Revenue at risk (M9) -------------------------------------------------

    def compute_revenue_risk_snapshot(self, ctx: AuthContext) -> RevenueRiskDTO:
        return self._container.revenue_risk_service.compute_snapshot(ctx)

    def get_latest_revenue_risk(self, ctx: AuthContext) -> RevenueRiskDTO | None:
        return self._container.revenue_risk_service.get_latest(ctx)

    def get_revenue_risk_trend(
        self, ctx: AuthContext, window_days: int = 90
    ) -> list[RevenueRiskDTO]:
        return self._container.revenue_risk_service.get_trend(ctx, window_days)

    def get_revenue_risk_breakdown(self, ctx: AuthContext, dimension: str) -> dict[str, float]:
        return self._container.revenue_risk_service.get_breakdown(ctx, dimension)

    def get_revenue_at_risk_queue(self, ctx: AuthContext, limit: int = 20) -> list[AtRiskDollarDTO]:
        return self._container.revenue_risk_service.get_at_risk_queue(ctx, limit)

    # --- Business rules (M10) -------------------------------------------------

    def list_business_rules(self, ctx: AuthContext) -> list[BusinessRuleDTO]:
        return self._container.business_rule_service.list_rules(ctx)

    def create_business_rule(self, ctx: AuthContext, req: CreateRuleRequest) -> BusinessRuleDTO:
        return self._container.business_rule_service.create_rule(ctx, req)

    def update_business_rule(
        self, ctx: AuthContext, rule_id: UUID, req: UpdateRuleRequest
    ) -> BusinessRuleDTO:
        return self._container.business_rule_service.update_rule(ctx, rule_id, req)

    def toggle_business_rule(
        self, ctx: AuthContext, rule_id: UUID, is_active: bool
    ) -> BusinessRuleDTO:
        return self._container.business_rule_service.toggle_rule(ctx, rule_id, is_active)

    def delete_business_rule(self, ctx: AuthContext, rule_id: UUID) -> None:
        self._container.business_rule_service.delete_rule(ctx, rule_id)

    # --- Recommendations (M10) ------------------------------------------------

    def generate_recommendations_for_customer(
        self, ctx: AuthContext, customer_id: UUID
    ) -> list[RecommendationDTO]:
        return self._container.recommendation_service.generate_for_customer(ctx, customer_id)

    def generate_recommendations_batch(self, ctx: AuthContext) -> RecommendationRunDTO:
        return self._container.recommendation_service.generate_batch(ctx)

    def accept_recommendation(self, ctx: AuthContext, recommendation_id: UUID) -> RecommendationDTO:
        return self._container.recommendation_service.accept(ctx, recommendation_id)

    def dismiss_recommendation(
        self, ctx: AuthContext, recommendation_id: UUID, reason: str
    ) -> RecommendationDTO:
        return self._container.recommendation_service.dismiss(ctx, recommendation_id, reason)

    def get_customer_recommendations(
        self, ctx: AuthContext, customer_id: UUID
    ) -> list[RecommendationDTO]:
        return self._container.recommendation_service.get_customer_recommendations(ctx, customer_id)

    # --- Campaigns (M11) -------------------------------------------------------

    def create_campaign(self, ctx: AuthContext, req: CreateCampaignRequest) -> CampaignDTO:
        return self._container.campaign_service.create_campaign(ctx, req)

    def submit_campaign_for_approval(self, ctx: AuthContext, campaign_id: UUID) -> CampaignDTO:
        return self._container.campaign_service.submit_for_approval(ctx, campaign_id)

    def approve_campaign(
        self, ctx: AuthContext, campaign_id: UUID, note: str | None = None
    ) -> CampaignDTO:
        return self._container.campaign_service.approve(ctx, campaign_id, note)

    def reject_campaign(
        self, ctx: AuthContext, campaign_id: UUID, note: str | None = None
    ) -> CampaignDTO:
        return self._container.campaign_service.reject(ctx, campaign_id, note)

    def cancel_campaign(self, ctx: AuthContext, campaign_id: UUID) -> CampaignDTO:
        return self._container.campaign_service.cancel(ctx, campaign_id)

    def activate_campaign(self, ctx: AuthContext, campaign_id: UUID) -> CampaignDTO:
        return self._container.campaign_service.activate(ctx, campaign_id)

    def record_campaign_contact(self, ctx: AuthContext, member_id: UUID) -> CampaignMemberDTO:
        return self._container.campaign_service.record_contact(ctx, member_id)

    def record_campaign_action_delivered(
        self, ctx: AuthContext, member_id: UUID
    ) -> CampaignMemberDTO:
        return self._container.campaign_service.record_action_delivered(ctx, member_id)

    def record_campaign_outcome(
        self, ctx: AuthContext, member_id: UUID, outcome: CampaignOutcome
    ) -> CampaignMemberDTO:
        return self._container.campaign_service.record_outcome(ctx, member_id, outcome)

    def get_campaign(self, ctx: AuthContext, campaign_id: UUID) -> CampaignDTO:
        return self._container.campaign_service.get_campaign(ctx, campaign_id)

    def list_campaigns(
        self, ctx: AuthContext, page: PageRequest, status: CampaignStatus | None = None
    ) -> Page[CampaignDTO]:
        return self._container.campaign_service.list_campaigns(ctx, page, status)

    def list_campaign_members(self, ctx: AuthContext, campaign_id: UUID) -> list[CampaignMemberDTO]:
        return self._container.campaign_service.list_members(ctx, campaign_id)

    def get_campaign_performance(
        self, ctx: AuthContext, campaign_id: UUID
    ) -> CampaignPerformanceDTO:
        return self._container.campaign_service.get_performance(ctx, campaign_id)

    # --- ROI simulator (M12) ---------------------------------------------------

    def simulate_roi(self, ctx: AuthContext, req: ScenarioRequest) -> ScenarioResultDTO:
        return self._container.roi_simulator_service.simulate(ctx, req)

    def save_roi_scenario(
        self, ctx: AuthContext, name: str, req: ScenarioRequest, result: ScenarioResultDTO
    ) -> ScenarioDTO:
        return self._container.roi_simulator_service.save_scenario(ctx, name, req, result)

    def list_roi_scenarios(self, ctx: AuthContext) -> list[ScenarioDTO]:
        return self._container.roi_simulator_service.list_scenarios(ctx)

    def compare_roi_scenarios(
        self, ctx: AuthContext, scenario_ids: list[UUID]
    ) -> ScenarioComparisonDTO:
        return self._container.roi_simulator_service.compare(ctx, scenario_ids)

    def convert_scenario_to_campaign(self, ctx: AuthContext, scenario_id: UUID) -> CampaignDTO:
        return self._container.roi_simulator_service.to_campaign(ctx, scenario_id)

    # --- Copilot (M14) ---------------------------------------------------------

    def ask_copilot(self, ctx: AuthContext, question: str) -> CopilotAnswerDTO:
        return self._container.copilot_service.ask(ctx, question)

    def list_supported_copilot_questions(self, ctx: AuthContext) -> list[SupportedQuestionDTO]:
        return self._container.copilot_service.list_supported_questions(ctx)

    # --- Notifications (M15) ----------------------------------------------------

    def list_notifications(
        self, ctx: AuthContext, page: PageRequest, *, unread_only: bool = False
    ) -> Page[NotificationDTO]:
        return self._container.notification_service.list_notifications(
            ctx, page, unread_only=unread_only
        )

    def unread_notification_count(self, ctx: AuthContext) -> int:
        return self._container.notification_service.unread_count(ctx)

    def mark_notifications_read(self, ctx: AuthContext, notification_ids: list[UUID]) -> int:
        return self._container.notification_service.mark_read(ctx, notification_ids)

    # --- Reports (M15) -----------------------------------------------------------

    def generate_report(self, ctx: AuthContext, req: GenerateReportRequest) -> ReportDTO:
        return self._container.report_service.generate_report(ctx, req)

    def list_reports(self, ctx: AuthContext, page: PageRequest) -> Page[ReportDTO]:
        return self._container.report_service.list_reports(ctx, page)

    def download_report(self, ctx: AuthContext, report_id: UUID) -> bytes:
        return self._container.report_service.download_report(ctx, report_id)

    # --- System Health / metrics (M15) --------------------------------------------

    def get_system_health(self, ctx: AuthContext, window_days: int = 7) -> SystemHealthDTO:
        return self._container.metrics_service.get_system_health(ctx, window_days)

    # --- Settings ------------------------------------------------------------

    def get_org_settings(self, ctx: AuthContext) -> OrgSettingsDTO:
        return self._container.settings_service.get_settings(ctx)

    def update_health_settings(
        self, ctx: AuthContext, req: UpdateHealthSettingsRequest
    ) -> OrgSettingsDTO:
        return self._container.settings_service.update_health_settings(ctx, req)
