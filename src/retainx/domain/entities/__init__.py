"""SQLAlchemy ORM entities, one module per aggregate.

Import every entity module here so ``Base.metadata`` is fully populated for
Alembic autogeneration and ``create_all`` in tests.
"""

from retainx.domain.entities.action import (
    ActionCatalog,
    ActionEffectiveness,
    BusinessRule,
    Recommendation,
)
from retainx.domain.entities.analytics import FeatureSnapshot, HealthScore
from retainx.domain.entities.base import Base, OrgScopedMixin, TimestampMixin
from retainx.domain.entities.campaign import Campaign, CampaignMember
from retainx.domain.entities.customer import Customer
from retainx.domain.entities.events import (
    NpsResponse,
    Payment,
    SupportTicket,
    Transaction,
    UsageEvent,
)
from retainx.domain.entities.imports import DataProfile, ImportJob
from retainx.domain.entities.ml import ChurnPrediction, ClvPrediction, MlModel
from retainx.domain.entities.organization import Organization
from retainx.domain.entities.platform import (
    AuditLog,
    MetricEvent,
    Notification,
    OrgSettings,
    Report,
)
from retainx.domain.entities.risk import RevenueRiskSnapshot
from retainx.domain.entities.roi import RoiScenario
from retainx.domain.entities.segments import Segment, SegmentMembership
from retainx.domain.entities.user import Invitation, User, UserSession

__all__ = [
    "ActionCatalog",
    "ActionEffectiveness",
    "AuditLog",
    "Base",
    "BusinessRule",
    "Campaign",
    "CampaignMember",
    "ChurnPrediction",
    "ClvPrediction",
    "Customer",
    "DataProfile",
    "FeatureSnapshot",
    "HealthScore",
    "ImportJob",
    "Invitation",
    "MetricEvent",
    "MlModel",
    "Notification",
    "NpsResponse",
    "OrgSettings",
    "Organization",
    "OrgScopedMixin",
    "Payment",
    "Recommendation",
    "Report",
    "RevenueRiskSnapshot",
    "RoiScenario",
    "Segment",
    "SegmentMembership",
    "SupportTicket",
    "TimestampMixin",
    "Transaction",
    "UsageEvent",
    "User",
    "UserSession",
]
