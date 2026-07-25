"""Campaign entities: campaigns and their per-customer membership
(ARCHITECTURE.md section 9.5, FR-CAM/FR-CLL).

``simulation_id`` (provenance back to a saved ROI scenario, M12) was added by
migration 0019 after ``roi_scenarios`` existed (incremental-column pattern,
ADR-0006).
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from retainx.domain.entities.base import Base, OrgScopedMixin, TimestampMixin
from retainx.domain.enums import CampaignOutcome, CampaignStatus

JSON_VARIANT = JSON().with_variant(JSONB, "postgresql")

# Default observation window (FR-CAM-01/FR-CLL-01) before outcomes are due.
DEFAULT_OBSERVATION_WINDOW_DAYS = 90


def _enum(python_enum: type, name: str, length: int = 20) -> Enum:
    return Enum(
        python_enum,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=length,
        values_callable=lambda enum: [member.value for member in enum],
    )


class Campaign(OrgScopedMixin, TimestampMixin, Base):
    __tablename__ = "campaigns"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    objective: Mapped[str | None] = mapped_column(Text)
    action_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("action_catalog.id"), nullable=False
    )
    action_params: Mapped[dict[str, Any]] = mapped_column(
        JSON_VARIANT, nullable=False, default=dict
    )
    cohort_filter: Mapped[dict[str, Any]] = mapped_column(JSON_VARIANT, nullable=False)
    budget: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    cost_per_customer: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    status: Mapped[CampaignStatus] = mapped_column(
        _enum(CampaignStatus, "campaign_status", 30), nullable=False, default=CampaignStatus.DRAFT
    )
    owner_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False)
    approver_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id"))
    approval_note: Mapped[str | None] = mapped_column(Text)
    starts_at: Mapped[date | None] = mapped_column(Date)
    ends_at: Mapped[date | None] = mapped_column(Date)
    observation_window_days: Mapped[int] = mapped_column(
        Integer, nullable=False, default=DEFAULT_OBSERVATION_WINDOW_DAYS
    )
    simulation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("roi_scenarios.id"), nullable=True
    )

    __table_args__ = (Index("ix_campaigns_org_status", "org_id", "status"),)


class CampaignMember(OrgScopedMixin, TimestampMixin, Base):
    """One customer's participation in a campaign.

    Baselines are frozen at activation time (``CampaignService.activate``)
    and never change afterward — realized lift (FR-CLL-02) is always measured
    against the exact churn probability and MRR the customer had when they
    were enrolled, not their current values.
    """

    __tablename__ = "campaign_members"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    campaign_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("campaigns.id"), nullable=False)
    customer_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("customers.id"), nullable=False)
    baseline_churn_prob: Mapped[Decimal] = mapped_column(Numeric(6, 5), nullable=False)
    baseline_mrr: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    contacted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    action_delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    outcome: Mapped[CampaignOutcome] = mapped_column(
        _enum(CampaignOutcome, "campaign_outcome"), nullable=False, default=CampaignOutcome.PENDING
    )
    outcome_recorded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint(
            "campaign_id", "customer_id", name="uq_campaign_members_campaign_customer"
        ),
        Index("ix_campaign_members_org_campaign", "org_id", "campaign_id"),
    )
