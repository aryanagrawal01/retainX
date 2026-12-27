"""ROI simulator DTOs (the service-layer contract, FR-ROI)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from retainx.features.campaigns.schemas import CohortFilterDTO


class ScenarioRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    action_code: str
    cohort_filter: CohortFilterDTO = Field(default_factory=CohortFilterDTO)
    cost_per_customer: Decimal
    fixed_cost: Decimal = Decimal("0")
    expected_uplift: float | None = None  # None -> defaulted from action effectiveness history


class BandResultDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    band: str
    uplift: float
    expected_customers_retained: float
    revenue_saved: float
    campaign_cost: float
    net_gain: float
    roi_pct: float | None


class ScenarioResultDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    cohort_size: int
    action_code: str
    action_name: str
    base_uplift: float
    uplift_is_default: bool
    campaign_cost: float
    bands: tuple[BandResultDTO, ...]
    break_even_uplift: float | None


class ScenarioDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    name: str
    request: ScenarioRequest
    result: ScenarioResultDTO
    created_at: datetime


class ScenarioComparisonDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    scenarios: tuple[ScenarioDTO, ...]
