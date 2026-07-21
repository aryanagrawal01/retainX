"""Health engine DTOs."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from retainx.domain.entities import HealthScore
from retainx.domain.enums import HealthBand


class HealthScoreDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    customer_id: UUID
    score: float
    band: HealthBand
    pillar_breakdown: dict[str, float]
    computed_at: datetime

    @classmethod
    def from_entity(cls, score: HealthScore) -> HealthScoreDTO:
        return cls(
            customer_id=score.customer_id,
            score=float(score.score),
            band=score.band,
            pillar_breakdown=dict(score.pillar_breakdown),
            computed_at=score.computed_at,
        )


class HealthPointDTO(BaseModel):
    """One point on a customer's health trend (FR-CH-04)."""

    model_config = ConfigDict(frozen=True)

    computed_at: datetime
    score: float
    band: HealthBand

    @classmethod
    def from_entity(cls, score: HealthScore) -> HealthPointDTO:
        return cls(computed_at=score.computed_at, score=float(score.score), band=score.band)


class HealthDistributionDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    by_band: dict[str, int]
    total: int
    computed_at: datetime | None


class HealthRunResultDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    customers_scored: int
    customers_without_features: int
    computed_at: datetime
