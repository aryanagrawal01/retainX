"""Composite health engine: weighting, bands, weight-change recompute."""

from __future__ import annotations

import pytest

from retainx.domain.enums import HealthBand, HealthPillar
from retainx.features.health.engine import band_for, compute_health

# A feature vector that maxes every pillar to 100.
FULL_HEALTH: dict[str, float | None] = {
    "recency_days": 0.0,
    "frequency_365d": 12.0,
    "frequency_90d": 3.0,
    "usage_events_30d": 30.0,
    "active_days_ratio_30d": 1.0,
    "usage_slope_90d": 0.0,
    "days_since_last_login": 0.0,
    "mrr": 100.0,
    "last_nps": 10.0,
    "tenure_months": 24.0,
    "months_to_contract_end": 12.0,
}

# A feature vector that drives every pillar toward 0.
POOR_HEALTH: dict[str, float | None] = {
    "recency_days": 365.0,
    "frequency_365d": 0.0,
    "frequency_90d": 0.0,
    "downgrade_count_365d": 5.0,
    "usage_events_30d": 0.0,
    "active_days_ratio_30d": 0.0,
    "days_since_last_login": 9999.0,
    "mrr": 100.0,
    "refund_amount_365d": 5000.0,
    "open_ticket_count": 20.0,
    "failed_payment_count_365d": 10.0,
    "last_nps": 0.0,
    "tenure_months": 0.0,
    "months_to_contract_end": 0.0,
}


class TestComposite:
    def test_full_health_is_100_and_healthy(self) -> None:
        result = compute_health(FULL_HEALTH)
        assert result.score == 100.0
        assert result.band is HealthBand.HEALTHY
        assert len(result.pillar_breakdown) == 9

    def test_poor_health_is_low_and_critical(self) -> None:
        result = compute_health(POOR_HEALTH)
        assert result.score < 25.0
        assert result.band is HealthBand.CRITICAL

    def test_single_pillar_weight_isolates_that_pillar(self) -> None:
        weights = {p.value: 0.0 for p in HealthPillar}
        weights[HealthPillar.RFM.value] = 1.0
        result = compute_health(FULL_HEALTH, weights=weights)
        assert result.score == 100.0  # rfm is 100 in FULL_HEALTH

    def test_weighted_average_is_exact(self) -> None:
        # rfm = 100, nps = 0; weights 3:1 -> (100*3 + 0*1)/4 = 75.
        features = {"recency_days": 0.0, "frequency_365d": 12.0, "last_nps": 0.0}
        weights = {p.value: 0.0 for p in HealthPillar}
        weights[HealthPillar.RFM.value] = 3.0
        weights[HealthPillar.NPS.value] = 1.0
        result = compute_health(features, weights=weights)
        assert result.score == 75.0
        assert result.band is HealthBand.HEALTHY

    def test_all_zero_weights_yields_zero(self) -> None:
        weights = {p.value: 0.0 for p in HealthPillar}
        assert compute_health(FULL_HEALTH, weights=weights).score == 0.0

    def test_missing_weight_counts_as_zero(self) -> None:
        # Only rfm weighted (others absent from the dict) -> composite = rfm.
        result = compute_health(FULL_HEALTH, weights={HealthPillar.RFM.value: 2.0})
        assert result.score == 100.0


class TestBands:
    @pytest.mark.parametrize(
        ("score", "expected"),
        [
            (100.0, HealthBand.HEALTHY),
            (75.0, HealthBand.HEALTHY),
            (74.99, HealthBand.WARNING),
            (50.0, HealthBand.WARNING),
            (49.99, HealthBand.HIGH_RISK),
            (25.0, HealthBand.HIGH_RISK),
            (24.99, HealthBand.CRITICAL),
            (0.0, HealthBand.CRITICAL),
        ],
    )
    def test_default_band_boundaries(self, score: float, expected: HealthBand) -> None:
        assert band_for(score, {"healthy": 75.0, "warning": 50.0, "high_risk": 25.0}) is expected

    def test_custom_thresholds(self) -> None:
        # Stricter: healthy requires 90.
        thresholds = {"healthy": 90.0, "warning": 60.0, "high_risk": 30.0}
        assert band_for(85.0, thresholds) is HealthBand.WARNING


def test_weight_change_recomputes_a_different_score() -> None:
    # Same features; shifting weight from a high pillar to a low one lowers the
    # composite — the FR-CH-02 "weights are configurable" behaviour.
    features = {"recency_days": 0.0, "frequency_365d": 12.0, "last_nps": 0.0}  # rfm=100, nps=0
    high = compute_health(
        features, weights={HealthPillar.RFM.value: 1.0, HealthPillar.NPS.value: 0.0}
    )
    low = compute_health(
        features, weights={HealthPillar.RFM.value: 0.0, HealthPillar.NPS.value: 1.0}
    )
    assert high.score == 100.0
    assert low.score == 0.0
    assert high.score != low.score
