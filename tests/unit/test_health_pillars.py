"""Hand-computed unit tests for each health pillar (FR-CH-01)."""

from __future__ import annotations

import pytest

from retainx.features.health import pillars


def features(**overrides: float | None) -> dict[str, float | None]:
    return dict(overrides)


class TestRfm:
    def test_recent_and_frequent_is_high(self) -> None:
        # recency 0 -> 100; frequency 12 -> 100; mean 100.
        assert pillars.rfm(features(recency_days=0.0, frequency_365d=12.0)) == 100.0

    def test_stale_and_infrequent_is_low(self) -> None:
        # recency 365 -> 0; frequency 0 -> 0.
        assert pillars.rfm(features(recency_days=365.0, frequency_365d=0.0)) == 0.0

    def test_midpoint(self) -> None:
        # recency 182.5 -> 50; frequency 6 -> 50; mean 50.
        assert pillars.rfm(features(recency_days=182.5, frequency_365d=6.0)) == 50.0


class TestPurchaseBehavior:
    def test_momentum(self) -> None:
        # 3 orders in 90d -> 100.
        assert pillars.purchase_behavior(features(frequency_90d=3.0)) == 100.0

    def test_downgrade_penalty(self) -> None:
        # momentum 100, one downgrade -20 -> 80.
        assert (
            pillars.purchase_behavior(features(frequency_90d=3.0, downgrade_count_365d=1.0)) == 80.0
        )

    def test_upgrade_bonus_capped(self) -> None:
        # No purchases but an upgrade: 0 + 10 = 10.
        assert pillars.purchase_behavior(features(upgrade_count_365d=1.0)) == 10.0


class TestProductUsage:
    def test_active_and_consistent(self) -> None:
        # activity 30 events -> 100; consistency 1.0 -> 100; mean 100; slope 0.
        assert (
            pillars.product_usage(features(usage_events_30d=30.0, active_days_ratio_30d=1.0))
            == 100.0
        )

    def test_slope_penalty_clamped(self) -> None:
        # activity 0, consistency 0, slope -1 -> adj clamped to -20 -> max(0, -20)=0.
        assert pillars.product_usage(features(usage_slope_90d=-1.0)) == 0.0

    def test_positive_slope_adds(self) -> None:
        # activity 15 events ->50; consistency 0; mean 25; slope +0.1 -> +10 -> 35.
        assert pillars.product_usage(features(usage_events_30d=15.0, usage_slope_90d=0.1)) == 35.0


class TestSupport:
    def test_clean_is_full(self) -> None:
        assert pillars.support_interactions(features()) == 100.0

    def test_penalties(self) -> None:
        # 1 open (-10), 1 complaint (-15), 0.5 negative (-20) -> 55.
        assert (
            pillars.support_interactions(
                features(
                    open_ticket_count=1.0, complaint_count_180d=1.0, negative_sentiment_ratio=0.5
                )
            )
            == 55.0
        )


class TestRefunds:
    def test_no_refunds_full(self) -> None:
        assert pillars.refunds(features(mrr=100.0)) == 100.0

    def test_refund_relative_to_annual(self) -> None:
        # mrr 100 -> annual 1200; refund 600 -> 50% penalty -> 50.
        assert pillars.refunds(features(mrr=100.0, refund_amount_365d=600.0)) == 50.0


class TestPaymentHistory:
    def test_clean_full(self) -> None:
        assert pillars.payment_history(features()) == 100.0

    def test_penalties(self) -> None:
        # 1 late (-15), 1 failed (-25), avg 5 days late (-10) -> 50.
        assert (
            pillars.payment_history(
                features(
                    late_payment_count_365d=1.0,
                    failed_payment_count_365d=1.0,
                    avg_days_late=5.0,
                )
            )
            == 50.0
        )


class TestEngagement:
    def test_recent_login_and_active(self) -> None:
        # login today -> 100; activity 1.0 -> 100; mean 100.
        assert (
            pillars.engagement(features(days_since_last_login=0.0, active_days_ratio_30d=1.0))
            == 100.0
        )

    def test_stale_login(self) -> None:
        # login 30d ago -> 0; activity 0 -> 0.
        assert pillars.engagement(features(days_since_last_login=30.0)) == 0.0

    def test_never_logged_in(self) -> None:
        # NEVER sentinel 9999 -> recency 0.
        assert pillars.engagement(features(days_since_last_login=9999.0)) == 0.0


class TestNps:
    def test_missing_is_neutral(self) -> None:
        assert pillars.nps(features(last_nps=None)) == 50.0

    def test_promoter(self) -> None:
        # nps 9 -> 90; no trend.
        assert pillars.nps(features(last_nps=9.0)) == 90.0

    def test_trend_adjustment(self) -> None:
        # nps 6 -> 60; trend +2 -> +10 -> 70.
        assert pillars.nps(features(last_nps=6.0, nps_trend=2.0)) == 70.0


class TestTenure:
    def test_long_tenure_full(self) -> None:
        # 24 months -> 100; no contract end.
        assert pillars.tenure(features(tenure_months=24.0)) == 100.0

    def test_renewal_penalty(self) -> None:
        # tenure 24 ->100; contract ends in 1 month -> penalty (3-1)/3*30 = 20 -> 80.
        assert pillars.tenure(features(tenure_months=24.0, months_to_contract_end=1.0)) == 80.0

    def test_no_penalty_when_contract_far(self) -> None:
        assert pillars.tenure(features(tenure_months=24.0, months_to_contract_end=12.0)) == 100.0

    def test_no_penalty_when_no_contract_end(self) -> None:
        # months_to_contract_end == 0 means "no contract date", not "ends now".
        assert pillars.tenure(features(tenure_months=24.0, months_to_contract_end=0.0)) == 100.0


def test_score_pillars_returns_all_nine() -> None:
    scores = pillars.score_pillars(features(mrr=100.0))
    assert len(scores) == 9
    assert all(0.0 <= v <= 100.0 for v in scores.values())


@pytest.mark.parametrize("bad", [-5.0, 200.0])
def test_clamp(bad: float) -> None:
    assert 0.0 <= pillars._clamp(bad) <= 100.0
