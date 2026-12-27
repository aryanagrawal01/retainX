"""Heuristic (and model-path) CLV computation (ARCHITECTURE.md section 15.6)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from retainx.features.clv.heuristic import (
    MAX_LIFESPAN_MONTHS,
    heuristic_clv,
    model_clv,
    monthly_churn_probability,
)


def test_monthly_probability_is_bounded() -> None:
    for prob in (0.0, 0.1, 0.5, 0.9, 0.999):
        monthly = monthly_churn_probability(prob, horizon_days=90)
        assert 0.0 <= monthly <= 1.0


def test_monthly_probability_increases_with_horizon_probability() -> None:
    low = monthly_churn_probability(0.1, horizon_days=90)
    high = monthly_churn_probability(0.6, horizon_days=90)
    assert high > low


def test_zero_probability_yields_near_zero_monthly_probability() -> None:
    assert monthly_churn_probability(0.0, horizon_days=90) < 1e-3


def test_heuristic_clv_components_are_internally_consistent() -> None:
    result = heuristic_clv(mrr=Decimal("100"), churn_probability=0.3, horizon_days=90)
    assert result.method == "heuristic"
    assert result.expected_revenue_12m > 0
    assert result.expected_revenue_24m >= result.expected_revenue_12m
    assert result.expected_profit_12m <= result.expected_revenue_12m
    # retention_value = revenue_12m * churn_probability
    expected_retention = round(float(result.expected_revenue_12m) * 0.3, 2)
    assert float(result.retention_value) == pytest.approx(expected_retention, abs=0.01)
    assert 0 < float(result.expected_lifespan_months) <= MAX_LIFESPAN_MONTHS


def test_near_zero_churn_probability_caps_lifespan() -> None:
    result = heuristic_clv(mrr=Decimal("50"), churn_probability=0.0001, horizon_days=90)
    assert float(result.expected_lifespan_months) <= MAX_LIFESPAN_MONTHS
    # Capped lifespan -> 12/24-month revenue caps at mrr * 12 / mrr * 24.
    assert float(result.expected_revenue_24m) <= 50.0 * 24 + 0.01


def test_higher_churn_probability_yields_lower_lifespan() -> None:
    low_risk = heuristic_clv(mrr=Decimal("100"), churn_probability=0.05, horizon_days=90)
    high_risk = heuristic_clv(mrr=Decimal("100"), churn_probability=0.8, horizon_days=90)
    assert high_risk.expected_lifespan_months < low_risk.expected_lifespan_months


def test_model_clv_uses_predicted_revenue_and_flags_method() -> None:
    result = model_clv(predicted_revenue_12m=1500.0, churn_probability=0.2, horizon_days=90)
    assert result.method == "model"
    assert result.expected_revenue_12m == Decimal("1500.00")
    assert float(result.retention_value) == pytest.approx(1500.0 * 0.2, abs=0.01)


def test_model_clv_never_predicts_negative_revenue() -> None:
    result = model_clv(predicted_revenue_12m=-500.0, churn_probability=0.5, horizon_days=90)
    assert result.expected_revenue_12m == Decimal("0.00")
