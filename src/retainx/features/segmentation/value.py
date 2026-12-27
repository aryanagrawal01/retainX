"""Value-tier segmentation (FR-SEG-02).

Ranks customers by a revenue value metric and splits them into quartile tiers
(Platinum/Gold/Silver/Bronze). Rank-based (not value-threshold) so the split is
deterministic and balanced; ties break by customer id for stability. Uses
annualized recurring revenue (mrr x 12), falling back to trailing-year revenue
when there is no MRR. CLV replaces this metric in M8 (ADR-0007).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from retainx.domain.enums import ValueTier

Features = Mapping[str, float | None]

# Quartile cut points (top-down): top 25% Platinum, next 25% Gold, etc.
_TIER_ORDER = (ValueTier.PLATINUM, ValueTier.GOLD, ValueTier.SILVER, ValueTier.BRONZE)


@dataclass(frozen=True, slots=True)
class ValueAssignment:
    customer_id: UUID
    tier: ValueTier
    value_metric: float


def value_metric(features: Features) -> float:
    mrr = features.get("mrr")
    mrr_value = float(mrr) if mrr is not None else 0.0
    if mrr_value > 0:
        return round(mrr_value * 12.0, 2)
    monetary = features.get("monetary_365d")
    return round(float(monetary), 2) if monetary is not None else 0.0


def assign_tiers(
    customers: Sequence[tuple[UUID, Features]],
) -> list[ValueAssignment]:
    """Assign each customer a quartile tier by descending value.

    Rank position determines the tier so tiers are balanced regardless of the
    value distribution; the top quartile is Platinum.
    """
    scored = [(cid, value_metric(feat)) for cid, feat in customers]
    # Highest value first; stable tie-break on customer id.
    scored.sort(key=lambda item: (-item[1], str(item[0])))
    total = len(scored)
    if total == 0:
        return []

    assignments: list[ValueAssignment] = []
    for rank, (cid, metric) in enumerate(scored):
        # Quartile index 0..3 by rank position.
        quartile = min(rank * 4 // total, 3)
        assignments.append(ValueAssignment(cid, _TIER_ORDER[quartile], metric))
    return assignments
