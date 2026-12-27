"""Recommendation scoring: Bayesian-smoothed success probability and expected
net value (ARCHITECTURE.md section 16.1 step 2)."""

from __future__ import annotations

from decimal import Decimal

# Total pseudo-observations the catalog default represents as a Bayesian
# prior (section 16.2): small samples regress to it, large samples dominate.
PRIOR_STRENGTH = 10.0


def bayesian_success_rate(
    attempts: int, successes: int, prior_mean: float, prior_strength: float = PRIOR_STRENGTH
) -> float:
    """``(successes + alpha) / (attempts + alpha + beta)`` with a Beta prior
    derived from ``prior_mean`` at ``prior_strength`` pseudo-observations.
    With zero attempts this returns exactly ``prior_mean``."""
    alpha = prior_mean * prior_strength
    beta = (1.0 - prior_mean) * prior_strength
    return (successes + alpha) / (attempts + alpha + beta)


def expected_net_value(
    retention_value: Decimal, success_probability: float, estimated_cost: Decimal
) -> Decimal:
    """``expected_value_saved - estimated_cost``, the ranking currency for
    recommendation candidates."""
    expected_value_saved = retention_value * Decimal(str(round(success_probability, 6)))
    return expected_value_saved - estimated_cost
