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
