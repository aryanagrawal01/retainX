"""Revenue-at-risk DTOs (the service-layer contract)."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from retainx.domain.entities import RevenueRiskSnapshot
from retainx.domain.enums import RiskBand

# Breakdown dimensions a snapshot's ``breakdown`` JSON is keyed by.
BREAKDOWN_DIMENSIONS = ("region", "product", "segment", "band")


class RevenueRiskDTO(BaseModel):
    """One org-wide revenue-at-risk computation."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    computed_at: datetime
    mrr_at_risk: float
    arr_at_risk: float
    breakdown: dict[str, dict[str, float]]

    @classmethod
    def from_entity(cls, snapshot: RevenueRiskSnapshot) -> RevenueRiskDTO:
        return cls(
            id=snapshot.id,
            computed_at=snapshot.computed_at,
            mrr_at_risk=float(snapshot.mrr_at_risk),
            arr_at_risk=float(snapshot.arr_at_risk),
            breakdown=dict(snapshot.breakdown),
        )


class AtRiskDollarDTO(BaseModel):
    """A customer on the at-risk queue, ranked by dollars at risk (FR-CP-02
    "get_at_risk sorted by $ at risk")."""

    model_config = ConfigDict(frozen=True)

    customer_id: UUID
    external_customer_id: str
    name: str
    mrr: float
    probability: float
    mrr_at_risk: float
    risk_band: RiskBand
