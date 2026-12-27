"""Domain-wide enumerations.

Values are the exact strings persisted in PostgreSQL CHECK constraints
(ARCHITECTURE.md section 9), so they must never be renamed casually.
"""

from __future__ import annotations

from enum import StrEnum


class Role(StrEnum):
    """RBAC roles (FR-RBAC-01). Permission matrix: ARCHITECTURE.md section 17.3."""

    ADMIN = "admin"
    EXECUTIVE = "executive"
    ANALYST = "analyst"
    CAMPAIGN_MANAGER = "campaign_manager"
    READONLY = "readonly"


class Environment(StrEnum):
    """Runtime environment; controls log rendering and safety defaults."""

    DEV = "dev"
    TEST = "test"
    PROD = "prod"


class CustomerStatus(StrEnum):
    """Lifecycle status of a customer account (ARCHITECTURE.md section 9.2)."""

    ACTIVE = "active"
    CHURNED = "churned"
    PAUSED = "paused"


class TransactionType(StrEnum):
    """Kinds of monetary events on a customer (section 9.2)."""

    PURCHASE = "purchase"
    RENEWAL = "renewal"
    UPGRADE = "upgrade"
    DOWNGRADE = "downgrade"
    REFUND = "refund"


class TicketSeverity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class Sentiment(StrEnum):
    POSITIVE = "positive"
    NEUTRAL = "neutral"
    NEGATIVE = "negative"


class PaymentStatus(StrEnum):
    PAID = "paid"
    LATE = "late"
    FAILED = "failed"
    PENDING = "pending"


class ImportEntityType(StrEnum):
    """Entity kinds an import job can target (section 9.3)."""

    CUSTOMERS = "customers"
    TRANSACTIONS = "transactions"
    USAGE = "usage"
    TICKETS = "tickets"
    PAYMENTS = "payments"
    NPS = "nps"


class ImportJobStatus(StrEnum):
    """Import job lifecycle states (FR-IMP-04).

    Transitions are enforced by a StateMachine; see
    ``features.imports.lifecycle``.
    """

    PENDING = "pending"
    VALIDATING = "validating"
    IMPORTING = "importing"
    COMPLETED = "completed"
    PARTIALLY_COMPLETED = "partially_completed"
    FAILED = "failed"


class HealthBand(StrEnum):
    """Customer health bands (FR-CH-03). Order matters: descending health."""

    HEALTHY = "healthy"
    WARNING = "warning"
    HIGH_RISK = "high_risk"
    CRITICAL = "critical"


class HealthPillar(StrEnum):
    """The nine pillars a composite health score is built from (FR-CH-01).

    Values are persisted as ``pillar_breakdown`` JSON keys and as
    ``org_settings.health_weights`` keys; never rename casually.
    """

    RFM = "rfm"
    PURCHASE_BEHAVIOR = "purchase_behavior"
    PRODUCT_USAGE = "product_usage"
    SUPPORT_INTERACTIONS = "support_interactions"
    REFUNDS = "refunds"
    PAYMENT_HISTORY = "payment_history"
    ENGAGEMENT = "engagement"
    NPS = "nps"
    TENURE = "tenure"


class SegmentScheme(StrEnum):
    """The three segmentation schemes (FR-SEG). Persisted in the segments table
    CHECK constraint; a customer holds one membership per scheme."""

    RFM = "rfm"
    VALUE = "value"
    BEHAVIORAL = "behavioral"


class RfmSegment(StrEnum):
    """Named RFM segments (FR-SEG-01). Values are stored segment names."""

    CHAMPIONS = "Champions"
    LOYAL = "Loyal"
    POTENTIAL_LOYALIST = "Potential Loyalist"
    NEW_CUSTOMER = "New Customer"
    PROMISING = "Promising"
    NEEDS_ATTENTION = "Needs Attention"
    AT_RISK = "At Risk"
    CANT_LOSE = "Can't Lose Them"
    HIBERNATING = "Hibernating"
    LOST = "Lost"


class ValueTier(StrEnum):
    """Value-segmentation tiers by revenue quantile (FR-SEG-02)."""

    PLATINUM = "Platinum"
    GOLD = "Gold"
    SILVER = "Silver"
    BRONZE = "Bronze"


class ModelType(StrEnum):
    """Kinds of ML model tracked in the registry (ARCHITECTURE.md section 9.4).

    Values are persisted in the ``ml_models.model_type`` CHECK constraint. M7
    trains ``churn`` models; ``clv`` and ``clustering`` are reserved for later
    milestones so the registry schema is stable from the start.
    """

    CHURN = "churn"
    CLV = "clv"
    CLUSTERING = "clustering"


class ModelStatus(StrEnum):
    """Lifecycle status of a registered model (FR-CP-05).

    Persisted in the ``ml_models.status`` CHECK constraint. A partial unique
    index guarantees at most one ``production`` model per (org, model_type);
    models are never deleted, only ``archived`` (ARCHITECTURE.md section 15.7).
    """

    STAGING = "staging"
    PRODUCTION = "production"
    ARCHIVED = "archived"


class ModelAlgorithm(StrEnum):
    """Training algorithms RetainX ships (ARCHITECTURE.md section 15.4).

    ``gradient_boosted_trees`` is RetainX's own deterministic numpy gradient
    boosting, standing in for the architecture's XGBoost slot; scikit-learn and
    XGBoost cannot be imported in the supported runtime (ADR-0008). The stored
    string is informational metadata, not a DB-constrained value.
    """

    LOGISTIC_REGRESSION = "logistic_regression"
    GRADIENT_BOOSTED_TREES = "gradient_boosted_trees"


class RiskBand(StrEnum):
    """Churn risk bands derived from calibrated probability (FR-CP-02).

    Persisted in the ``churn_predictions.risk_band`` CHECK constraint. Boundaries
    are the section 15.5 defaults (low < 0.25 <= medium < 0.50 <= high < 0.75 <=
    critical); order matters (ascending risk).
    """

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class ActionCategory(StrEnum):
    """Kinds of retention action in the catalog (ARCHITECTURE.md section 9.5)."""

    OFFER = "offer"
    TOUCH = "touch"
    SERVICE = "service"
    PROGRAM = "program"


class RuleEffect(StrEnum):
    """What a matched business rule does to a recommendation candidate
    (FR-BRE-01). Persisted in the ``business_rules.effect`` CHECK constraint."""

    BLOCK = "block"
    CAP_DISCOUNT = "cap_discount"
    REQUIRE_APPROVAL = "require_approval"
    FORCE_ESCALATE = "force_escalate"


class RecommendationStatus(StrEnum):
    """Lifecycle of a generated recommendation (FR-REC-01).

    Persisted in the ``recommendations.status`` CHECK constraint.
    """

    PROPOSED = "proposed"
    ACCEPTED = "accepted"
    DISMISSED = "dismissed"
    SUPERSEDED = "superseded"


class CampaignStatus(StrEnum):
    """Campaign lifecycle (FR-CAM-02). Persisted in the ``campaigns.status``
    CHECK constraint; transitions enforced by ``campaigns/lifecycle.py``."""

    DRAFT = "draft"
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    REJECTED = "rejected"
    ACTIVE = "active"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    ARCHIVED = "archived"


class CampaignOutcome(StrEnum):
    """A campaign member's closed-loop outcome (FR-CLL-01). Persisted in the
    ``campaign_members.outcome`` CHECK constraint."""

    PENDING = "pending"
    RETAINED = "retained"
    CHURNED = "churned"
    EXCLUDED = "excluded"


class NotificationType(StrEnum):
    """In-app notification emission points (FR-NOT-01)."""

    CRITICAL_RISK_CUSTOMERS = "critical_risk_customers"
    CAMPAIGN_APPROVAL_PENDING = "campaign_approval_pending"
    IMPORT_COMPLETED = "import_completed"
    IMPORT_FAILED = "import_failed"
    MODEL_RETRAINED = "model_retrained"


class ReportType(StrEnum):
    """The four v1.0 report types (FR-REP-01). Persisted in the
    ``reports.report_type`` CHECK constraint."""

    EXECUTIVE = "executive"
    CAMPAIGN = "campaign"
    CUSTOMER = "customer"
    BOARD = "board"
