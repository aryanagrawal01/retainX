"""Customer DTOs."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from retainx.domain.entities import Customer
from retainx.domain.enums import CampaignOutcome, CampaignStatus, CustomerStatus
from retainx.features.churn.schemas import ChurnPredictionDTO
from retainx.features.clv.schemas import ClvPredictionDTO
from retainx.features.health.schemas import HealthPointDTO
from retainx.features.recommendations.schemas import RecommendationDTO
from retainx.features.root_cause.schemas import CustomerRootCauseDTO


class CustomerSummaryDTO(BaseModel):
    """Compact row for the customer list."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    external_customer_id: str
    name: str
    email: str | None
    region: str | None
    product: str | None
    mrr: Decimal
    status: CustomerStatus

    @classmethod
    def from_entity(cls, customer: Customer) -> CustomerSummaryDTO:
        return cls(
            id=customer.id,
            external_customer_id=customer.external_customer_id,
            name=customer.name,
            email=customer.email,
            region=customer.region,
            product=customer.product,
            mrr=customer.mrr,
            status=customer.status,
        )


class CustomerDTO(BaseModel):
    """Full customer record (customer 360 core; enriched in later milestones)."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    external_customer_id: str
    name: str
    email: str | None
    phone: str | None
    region: str | None
    country: str | None
    product: str | None
    plan: str | None
    signup_date: date | None
    mrr: Decimal
    contract_end_date: date | None
    status: CustomerStatus
    churned_at: date | None
    attributes: dict[str, Any]

    @classmethod
    def from_entity(cls, customer: Customer) -> CustomerDTO:
        return cls(
            id=customer.id,
            external_customer_id=customer.external_customer_id,
            name=customer.name,
            email=customer.email,
            phone=customer.phone,
            region=customer.region,
            country=customer.country,
            product=customer.product,
            plan=customer.plan,
            signup_date=customer.signup_date,
            mrr=customer.mrr,
            contract_end_date=customer.contract_end_date,
            status=customer.status,
            churned_at=customer.churned_at,
            attributes=dict(customer.attributes),
        )


class CustomerStatsDTO(BaseModel):
    """Aggregate counts for the customer list header."""

    model_config = ConfigDict(frozen=True)

    total: int
    by_status: dict[str, int]


class TimelineEntryDTO(BaseModel):
    """One entry on a customer's Customer 360 event timeline (FR-DASH-03)."""

    model_config = ConfigDict(frozen=True)

    kind: str
    occurred_at: datetime
    summary: str
    detail: dict[str, Any]


class CampaignHistoryEntryDTO(BaseModel):
    """One campaign a customer has been enrolled in, with that customer's
    own membership outcome (FR-DASH-03's campaign-history panel)."""

    model_config = ConfigDict(frozen=True)

    campaign_id: UUID
    campaign_name: str
    campaign_status: CampaignStatus
    contacted_at: datetime | None
    outcome: CampaignOutcome
    outcome_recorded_at: datetime | None


class Customer360DTO(BaseModel):
    """Full Customer 360 view (FR-DASH-03): profile, health trend, churn +
    SHAP drivers, root cause, CLV, event timeline, recommendations, and
    campaign history — each field is a direct read of an already-stored
    computation from an earlier milestone, not a new derived metric."""

    model_config = ConfigDict(frozen=True)

    profile: CustomerDTO
    health_trend: list[HealthPointDTO]
    latest_prediction: ChurnPredictionDTO | None
    root_cause: CustomerRootCauseDTO | None
    latest_clv: ClvPredictionDTO | None
    timeline: list[TimelineEntryDTO]
    recommendations: list[RecommendationDTO]
    campaign_history: list[CampaignHistoryEntryDTO]
