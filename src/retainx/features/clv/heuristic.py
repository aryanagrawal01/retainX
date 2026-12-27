"""Heuristic CLV fallback (ARCHITECTURE.md section 15.6, FR-CLV-02).

Used whenever there is no production CLV model (cold start) — always
available, deterministic, and requires only a customer's MRR and their
current churn probability.

    expected_lifespan = 1 / max(churn_prob_monthly, eps)
    CLV               = mrr * min(expected_lifespan, horizon) * margin
    retention_value   = CLV * churn_probability

The stored churn probability is over the model's training horizon (30/60/90
days, ``TrainRequest.horizon_days``), not a month, so it is first converted to
an equivalent monthly probability under a constant-hazard (exponential
survival) assumption — the standard conversion between a probability over one
window and another.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

# Revenue not captured by direct costs (support, delivery, etc.); a module
# constant until org-configurable margins are added (a later milestone).
DEFAULT_MARGIN = 0.70
# Cap on expected lifespan so a near-zero monthly churn probability cannot
# blow up into an implausible multi-decade lifetime value.
MAX_LIFESPAN_MONTHS = 60.0
_EPS = 1e-4
_DAYS_PER_MONTH = 30.44


@dataclass(frozen=True)
class ClvComponents:
    """The full set of stored CLV fields for one prediction (M9)."""

    expected_revenue_12m: Decimal
    expected_revenue_24m: Decimal
    expected_profit_12m: Decimal
    expected_lifespan_months: Decimal
    retention_value: Decimal
    method: str


def monthly_churn_probability(probability: float, horizon_days: int) -> float:
    """Convert a churn probability observed over ``horizon_days`` to an
    equivalent monthly probability, assuming a constant hazard rate: the
    per-period survival probabilities compose multiplicatively, so the
    monthly survival rate is the ``horizon_days``-th root (in months) of the
    horizon survival rate."""
    horizon_months = max(horizon_days / _DAYS_PER_MONTH, _EPS)
    survival = max(1.0 - probability, _EPS)
    monthly_survival = float(survival ** (1.0 / horizon_months))
    return min(1.0 - monthly_survival, 1.0 - _EPS)


def heuristic_clv(
    mrr: Decimal,
    churn_probability: float,
    horizon_days: int,
    margin: float = DEFAULT_MARGIN,
    max_lifespan_months: float = MAX_LIFESPAN_MONTHS,
) -> ClvComponents:
    """The always-available heuristic CLV estimate for one customer."""
    monthly_prob = monthly_churn_probability(churn_probability, horizon_days)
    lifespan_months = min(1.0 / max(monthly_prob, _EPS), max_lifespan_months)
    mrr_f = float(mrr)

    revenue_12m = mrr_f * min(lifespan_months, 12.0)
    revenue_24m = mrr_f * min(lifespan_months, 24.0)
    profit_12m = revenue_12m * margin
    retention_value = revenue_12m * churn_probability

    return ClvComponents(
        expected_revenue_12m=_money(revenue_12m),
        expected_revenue_24m=_money(revenue_24m),
        expected_profit_12m=_money(profit_12m),
        expected_lifespan_months=Decimal(str(round(lifespan_months, 1))),
        retention_value=_money(retention_value),
        method="heuristic",
    )


def model_clv(
    predicted_revenue_12m: float,
    churn_probability: float,
    horizon_days: int,
    margin: float = DEFAULT_MARGIN,
    max_lifespan_months: float = MAX_LIFESPAN_MONTHS,
) -> ClvComponents:
    """CLV components from a trained regressor's 12-month revenue prediction.

    24-month revenue extrapolates the model's 12-month figure by the
    probability the customer survives into year two (a documented,
    deliberately simple extension — the model itself only predicts one
    target, section 15.6); lifespan still uses the heuristic's hazard-based
    formula, since the regressor has no lifespan output of its own.
    """
    monthly_prob = monthly_churn_probability(churn_probability, horizon_days)
    lifespan_months = min(1.0 / max(monthly_prob, _EPS), max_lifespan_months)
    revenue_12m = max(predicted_revenue_12m, 0.0)
    survives_year_two = 1.0 - churn_probability
    revenue_24m = revenue_12m * (1.0 + survives_year_two)
    profit_12m = revenue_12m * margin
    retention_value = revenue_12m * churn_probability

    return ClvComponents(
        expected_revenue_12m=_money(revenue_12m),
        expected_revenue_24m=_money(revenue_24m),
        expected_profit_12m=_money(profit_12m),
        expected_lifespan_months=Decimal(str(round(lifespan_months, 1))),
        retention_value=_money(retention_value),
        method="model",
    )


def _money(value: float) -> Decimal:
    return Decimal(str(round(value, 2)))
