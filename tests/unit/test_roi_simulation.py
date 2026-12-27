"""ROI scenario math against hand-computed fixtures (FR-ROI-02)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from retainx.features.roi.simulation import simulate


def test_expected_band_matches_hand_computed_values() -> None:
    # Two customers: $100 MRR / 0.5 churn prob, $200 MRR / 0.25 churn prob.
    cohort = [(Decimal("100"), Decimal("0.5")), (Decimal("200"), Decimal("0.25"))]
    result = simulate(
        cohort, cost_per_customer=Decimal("10"), fixed_cost=Decimal("50"), base_uplift=0.2
    )

    # campaign_cost = 50 + 10*2 = 70
    assert result.campaign_cost == Decimal("70.00")
    assert result.cohort_size == 2

    expected = next(b for b in result.bands if b.band == "expected")
    assert expected.uplift == pytest.approx(0.2)
    # expected_retained = 0.5*0.2 + 0.25*0.2 = 0.15
    assert expected.expected_customers_retained == pytest.approx(0.15)
    # revenue_saved = 100*0.5*0.2 + 200*0.25*0.2 = 10 + 10 = 20
    assert expected.revenue_saved == Decimal("20.00")
    # net_gain = 20 - 70 = -50
    assert expected.net_gain == Decimal("-50.00")
    assert expected.roi_pct == pytest.approx((20.0 - 70.0) / 70.0)


def test_pessimistic_and_optimistic_bands_scale_uplift() -> None:
    cohort = [(Decimal("100"), Decimal("1.0"))]
    result = simulate(
        cohort, cost_per_customer=Decimal("0"), fixed_cost=Decimal("0"), base_uplift=0.4
    )
    pessimistic = next(b for b in result.bands if b.band == "pessimistic")
    optimistic = next(b for b in result.bands if b.band == "optimistic")
    assert pessimistic.uplift == pytest.approx(0.2)
    assert optimistic.uplift == pytest.approx(0.6)
    # With zero cost, ROI is undefined (no denominator).
    assert pessimistic.roi_pct is None


def test_optimistic_band_uplift_is_capped_at_one() -> None:
    cohort = [(Decimal("100"), Decimal("1.0"))]
    result = simulate(
        cohort, cost_per_customer=Decimal("1"), fixed_cost=Decimal("0"), base_uplift=0.8
    )
    optimistic = next(b for b in result.bands if b.band == "optimistic")
    # 0.8 * 1.5 = 1.2, capped to 1.0
    assert optimistic.uplift == pytest.approx(1.0)


def test_break_even_uplift_hand_computed() -> None:
    # One customer, $100 MRR, 0.5 churn prob -> revenue-per-unit-uplift = 50.
    cohort = [(Decimal("100"), Decimal("0.5"))]
    result = simulate(
        cohort, cost_per_customer=Decimal("0"), fixed_cost=Decimal("25"), base_uplift=0.1
    )
    # campaign_cost = 25; break_even_uplift = 25 / 50 = 0.5
    assert result.break_even_uplift == pytest.approx(0.5)


def test_break_even_uplift_is_none_when_cohort_has_no_at_risk_revenue() -> None:
    cohort = [(Decimal("100"), Decimal("0"))]
    result = simulate(
        cohort, cost_per_customer=Decimal("1"), fixed_cost=Decimal("0"), base_uplift=0.1
    )
    assert result.break_even_uplift is None


def test_empty_cohort_has_zero_customers_and_no_break_even() -> None:
    result = simulate(
        [], cost_per_customer=Decimal("10"), fixed_cost=Decimal("100"), base_uplift=0.2
    )
    assert result.cohort_size == 0
    assert result.campaign_cost == Decimal("100.00")
    for band in result.bands:
        assert band.expected_customers_retained == 0
        assert band.revenue_saved == Decimal("0.00")
        assert band.net_gain == Decimal("-100.00")
    assert result.break_even_uplift is None
