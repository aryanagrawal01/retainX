"""Campaign DTOs (the service-layer contract)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from retainx.domain.entities.campaign import DEFAULT_OBSERVATION_WINDOW_DAYS
from retainx.domain.enums import CampaignOutcome, CampaignStatus, CustomerStatus


class CohortFilterDTO(BaseModel):
    """Mirrors ``CustomerFilter`` as a serializable request/storage shape —
    ``CustomerFilter`` itself is a plain dataclass, not a Pydantic model."""

    model_config = ConfigDict(frozen=True)

    query: str | None = None
    status: CustomerStatus | None = None
    region: str | None = None
    product: str | None = None


class CreateCampaignRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str = Field(min_length=1, max_length=200)
    objective: str | None = None
    action_code: str
    action_params: dict[str, Any] = Field(default_factory=dict)
    cohort_filter: CohortFilterDTO = Field(default_factory=CohortFilterDTO)
    budget: Decimal
    cost_per_customer: Decimal
    starts_at: date | None = None
    ends_at: date | None = None
    observation_window_days: int = DEFAULT_OBSERVATION_WINDOW_DAYS
    simulation_id: UUID | None = None


class CampaignDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    name: str
    objective: str | None
    action_code: str
    action_name: str
    action_params: dict[str, Any]
    cohort_filter: dict[str, Any]
    budget: float
    cost_per_customer: float
    status: CampaignStatus
    owner_id: UUID
    approver_id: UUID | None
    approval_note: str | None
    starts_at: date | None
    ends_at: date | None
    observation_window_days: int
    simulation_id: UUID | None
    member_count: int
    created_at: datetime


class CampaignMemberDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    campaign_id: UUID
    customer_id: UUID
    external_customer_id: str
    name: str
    baseline_churn_prob: float
    baseline_mrr: float
    contacted_at: datetime | None
    action_delivered_at: datetime | None
    outcome: CampaignOutcome
    outcome_recorded_at: datetime | None


class CampaignPerformanceDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    campaign_id: UUID
    total_members: int
    contacted_count: int
    retained_count: int
    churned_count: int
    pending_count: int
    excluded_count: int
    observed_retention_rate: float | None
    expected_retention_rate: float | None
    retention_lift: float | None
    realized_revenue_saved: float
    realized_cost: float
    realized_roi: float | None
    cost_per_retained: float | None
