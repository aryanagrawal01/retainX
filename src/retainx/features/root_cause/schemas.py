"""Root-cause DTOs (the service-layer contract)."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class ShapDriverDTO(BaseModel):
    """One signed feature contribution from a prediction's stored attribution."""

    model_config = ConfigDict(frozen=True)

    feature: str
    value: float
    contribution: float


class RootCauseDTO(BaseModel):
    """One business reason code behind a customer's churn risk."""

    model_config = ConfigDict(frozen=True)

    reason_code: str
    label: str
    top_feature: str
    contribution: float


class CustomerRootCauseDTO(BaseModel):
    """A customer's full root-cause picture: reasons plus the raw drivers."""

    model_config = ConfigDict(frozen=True)

    customer_id: UUID
    predicted_at: datetime
    probability: float
    confidence: float
    causes: tuple[RootCauseDTO, ...]
    drivers: tuple[ShapDriverDTO, ...]


class DriverAggregateDTO(BaseModel):
    """Org-level aggregation: how many at-risk customers cite each reason."""

    model_config = ConfigDict(frozen=True)

    reason_code: str
    label: str
    customer_count: int
    share: float
