"""Recommendation candidate generation and scoring math (section 16.1)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from retainx.features.recommendations.affinity import candidate_action_codes
from retainx.features.recommendations.scoring import bayesian_success_rate, expected_net_value


def test_candidate_action_codes_dedupes_across_reason_codes() -> None:
    codes = candidate_action_codes(["usage_decline", "downgrade"])
    # dedicated_manager appears in both affinity lists but only once, and in
    # the order its reason code was encountered.
    assert codes == [
        "education_campaign",
        "free_trial",
        "dedicated_manager",
        "premium_upgrade_offer",
    ]


def test_candidate_action_codes_ignores_unknown_reason_codes() -> None:
    assert candidate_action_codes(["not_a_real_code"]) == []
    assert candidate_action_codes([]) == []


def test_bayesian_rate_with_zero_attempts_equals_prior_mean() -> None:
    assert bayesian_success_rate(0, 0, prior_mean=0.25) == pytest.approx(0.25)


def test_bayesian_rate_regresses_small_samples_to_prior() -> None:
    # One success out of one attempt is a long way from certainty; with a
    # 10-observation prior it should land far below 1.0.
    rate = bayesian_success_rate(1, 1, prior_mean=0.2)
    assert 0.2 < rate < 0.5


def test_bayesian_rate_large_samples_dominate_prior() -> None:
    # 900/1000 successes should land close to 0.9 regardless of a low prior.
    rate = bayesian_success_rate(1000, 900, prior_mean=0.1)
    assert rate == pytest.approx(0.9, abs=0.02)


def test_expected_net_value_subtracts_cost() -> None:
    net = expected_net_value(
        retention_value=Decimal("1000"), success_probability=0.5, estimated_cost=Decimal("100")
    )
    assert net == Decimal("400.0")  # 1000 * 0.5 - 100


def test_expected_net_value_can_be_negative() -> None:
    net = expected_net_value(
        retention_value=Decimal("10"), success_probability=0.1, estimated_cost=Decimal("50")
    )
    assert net < 0
