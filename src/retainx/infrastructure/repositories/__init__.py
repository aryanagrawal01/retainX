"""SQLAlchemy implementations of the domain repository protocols."""

from retainx.infrastructure.repositories.action import (
    SqlActionCatalogRepository,
    SqlActionEffectivenessRepository,
    SqlBusinessRuleRepository,
    SqlRecommendationRepository,
)
from retainx.infrastructure.repositories.campaigns import (
    SqlCampaignMemberRepository,
    SqlCampaignRepository,
)
from retainx.infrastructure.repositories.clv import (
    SqlClvPredictionRepository,
    SqlClvTrainingDataRepository,
)
from retainx.infrastructure.repositories.customer import SqlCustomerRepository
from retainx.infrastructure.repositories.events import SqlEventRepository
from retainx.infrastructure.repositories.features import (
    SqlFeatureSnapshotRepository,
    SqlFeatureSourceRepository,
)
from retainx.infrastructure.repositories.health import (
    SqlHealthScoreRepository,
    SqlOrgSettingsRepository,
)
from retainx.infrastructure.repositories.identity import (
    SqlAuditLogRepository,
    SqlInvitationRepository,
    SqlOrganizationRepository,
    SqlSessionRepository,
    SqlUserRepository,
)
from retainx.infrastructure.repositories.imports import (
    SqlDataProfileRepository,
    SqlImportJobRepository,
)
from retainx.infrastructure.repositories.ml_models import SqlMlModelRepository
from retainx.infrastructure.repositories.platform import (
    SqlMetricEventRepository,
    SqlNotificationRepository,
    SqlReportRepository,
)
from retainx.infrastructure.repositories.predictions import SqlChurnPredictionRepository
from retainx.infrastructure.repositories.risk import SqlRevenueRiskSnapshotRepository
from retainx.infrastructure.repositories.roi import SqlRoiScenarioRepository
from retainx.infrastructure.repositories.segments import (
    SqlSegmentMembershipRepository,
    SqlSegmentRepository,
)
from retainx.infrastructure.repositories.timeline import SqlCustomerTimelineRepository
from retainx.infrastructure.repositories.training import SqlTrainingDataRepository

__all__ = [
    "SqlActionCatalogRepository",
    "SqlActionEffectivenessRepository",
    "SqlAuditLogRepository",
    "SqlBusinessRuleRepository",
    "SqlCampaignMemberRepository",
    "SqlCampaignRepository",
    "SqlChurnPredictionRepository",
    "SqlClvPredictionRepository",
    "SqlClvTrainingDataRepository",
    "SqlCustomerRepository",
    "SqlCustomerTimelineRepository",
    "SqlDataProfileRepository",
    "SqlEventRepository",
    "SqlFeatureSnapshotRepository",
    "SqlFeatureSourceRepository",
    "SqlHealthScoreRepository",
    "SqlImportJobRepository",
    "SqlInvitationRepository",
    "SqlMetricEventRepository",
    "SqlMlModelRepository",
    "SqlNotificationRepository",
    "SqlOrgSettingsRepository",
    "SqlOrganizationRepository",
    "SqlRecommendationRepository",
    "SqlReportRepository",
    "SqlRevenueRiskSnapshotRepository",
    "SqlRoiScenarioRepository",
    "SqlSegmentMembershipRepository",
    "SqlSegmentRepository",
    "SqlSessionRepository",
    "SqlTrainingDataRepository",
    "SqlUserRepository",
]
