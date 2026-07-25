"""ROI scenario math (ARCHITECTURE.md section 3.15, FR-ROI-02).

Pure function over a resolved cohort's ``(mrr, churn_probability)`` pairs —
no I/O, fully unit-testable on hand-computed fixtures. Each cohort member's
expected contribution to "customers retained" is their own churn
probability times the campaign's uplift (the probability the action
prevents *that* churn) — the same per-customer expectation convention
``expected_net_value`` uses for a single recommendation candidate
(``recommendations/scoring.py``), just summed across a cohort instead of
scored for one customer.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

_CENTS = Decimal("0.01")

# Three-band multipliers on the base (expected) uplift (FR-ROI-02). Fixed and
# deterministic rather than statistically derived (e.g. a confidence interval
# on the historical success rate) — simulator inputs are already a "what if"
# exploration, not a forecast requiring its own uncertainty model.
BAND_MULTIPLIERS: tuple[tuple[str, float], ...] = (
    ("pessimistic", 0.5),
    ("expected", 1.0),
    ("optimistic", 1.5),
)


@dataclass(frozen=True)
class BandResult:
    band: str
    uplift: float
    expected_customers_retained: float
    revenue_saved: Decimal
    campaign_cost: Decimal
    net_gain: Decimal
    roi_pct: float | None


@dataclass(frozen=True)
class SimulationResult:
    cohort_size: int
    base_uplift: float
    campaign_cost: Decimal
    bands: tuple[BandResult, ...]
    break_even_uplift: float | None


def simulate(
    cohort: Sequence[tuple[Decimal, Decimal]],
    cost_per_customer: Decimal,
    fixed_cost: Decimal,
    base_uplift: float,
) -> SimulationResult:
    """``cohort`` is ``(mrr, churn_probability)`` per resolved customer."""
    cohort_size = len(cohort)
    campaign_cost = (fixed_cost + cost_per_customer * cohort_size).quantize(_CENTS)

    bands = tuple(
        _band(name, min(base_uplift * multiplier, 1.0), cohort, campaign_cost)
        for name, multiplier in BAND_MULTIPLIERS
    )

    # Revenue saved scales linearly in uplift (each customer contributes
    # mrr_i * churn_prob_i * uplift), so break-even solves a straight line:
    # campaign_cost == uplift * sum(mrr_i * churn_prob_i).
    revenue_per_unit_uplift = sum((mrr * prob for mrr, prob in cohort), Decimal("0"))
    break_even_uplift = (
        float(campaign_cost / revenue_per_unit_uplift) if revenue_per_unit_uplift > 0 else None
    )

    return SimulationResult(
        cohort_size=cohort_size,
        base_uplift=base_uplift,
        campaign_cost=campaign_cost,
        bands=bands,
        break_even_uplift=break_even_uplift,
    )


def _band(
    name: str,
    uplift: float,
    cohort: Sequence[tuple[Decimal, Decimal]],
    campaign_cost: Decimal,
) -> BandResult:
    expected_retained = sum(float(prob) * uplift for _mrr, prob in cohort)
    revenue_saved = sum(
        (mrr * Decimal(str(round(float(prob) * uplift, 6))) for mrr, prob in cohort), Decimal("0")
    ).quantize(_CENTS)
    net_gain = revenue_saved - campaign_cost
    roi_pct = float(net_gain / campaign_cost) if campaign_cost > 0 else None
    return BandResult(
        band=name,
        uplift=uplift,
        expected_customers_retained=expected_retained,
        revenue_saved=revenue_saved,
        campaign_cost=campaign_cost,
        net_gain=net_gain,
        roi_pct=roi_pct,
    )
