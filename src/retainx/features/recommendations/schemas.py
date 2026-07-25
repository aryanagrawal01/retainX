"""Recommendation DTOs (the service-layer contract)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from retainx.domain.enums import RecommendationStatus


class RecommendationDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    customer_id: UUID
    action_code: str
    action_name: str
    rank: int
    rationale: str
    reason_codes: list[str]
    success_probability: float
    estimated_cost: float
    expected_value_saved: float
    applied_rules: list[dict[str, Any]]
    status: RecommendationStatus
    generated_at: datetime


class RecommendationRunDTO(BaseModel):
    """Outcome of a batch recommendation-generation run."""

    model_config = ConfigDict(frozen=True)

    generated_at: datetime
    total_customers: int
    customers_with_recommendations: int
    total_recommendations: int
    skipped_no_prediction: int
