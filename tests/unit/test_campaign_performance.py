"""Realized campaign performance math (FR-CLL-02)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest

from retainx.domain.entities import CampaignMember
from retainx.domain.enums import CampaignOutcome
from retainx.features.campaigns.performance import compute_performance


def _member(
    *,
    baseline_churn_prob: str,
    baseline_mrr: str,
    outcome: CampaignOutcome,
    contacted: bool = True,
) -> CampaignMember:
    return CampaignMember(
        id=uuid4(),
        org_id=uuid4(),
        campaign_id=uuid4(),
        customer_id=uuid4(),
        baseline_churn_prob=Decimal(baseline_churn_prob),
        baseline_mrr=Decimal(baseline_mrr),
        contacted_at=None if not contacted else datetime(2026, 1, 1, tzinfo=UTC),
        outcome=outcome,
    )


def test_empty_campaign_has_no_rates() -> None:
    report = compute_performance([], cost_per_customer=Decimal("10"))
    assert report.total_members == 0
    assert report.observed_retention_rate is None
    assert report.expected_retention_rate is None
    assert report.retention_lift is None
    assert report.realized_cost == Decimal("0.00")
    assert report.realized_roi is None
    assert report.cost_per_retained is None


def test_pending_and_excluded_do_not_count_toward_rates() -> None:
    members = [
        _member(baseline_churn_prob="0.5", baseline_mrr="100", outcome=CampaignOutcome.PENDING),
        _member(baseline_churn_prob="0.5", baseline_mrr="100", outcome=CampaignOutcome.EXCLUDED),
    ]
    report = compute_performance(members, cost_per_customer=Decimal("10"))
    assert report.observed_retention_rate is None
    assert report.pending_count == 1
    assert report.excluded_count == 1


def test_retention_lift_positive_when_campaign_beats_baseline() -> None:
    # Baseline churn probability 0.5 (expected retention 0.5); everyone retained.
    members = [
        _member(baseline_churn_prob="0.5", baseline_mrr="100", outcome=CampaignOutcome.RETAINED)
        for _ in range(4)
    ]
    report = compute_performance(members, cost_per_customer=Decimal("10"))
    assert report.observed_retention_rate == 1.0
    assert report.expected_retention_rate == pytest.approx(0.5)
    assert report.retention_lift == pytest.approx(0.5)


def test_realized_revenue_only_counts_retained_members() -> None:
    members = [
        _member(baseline_churn_prob="0.3", baseline_mrr="200", outcome=CampaignOutcome.RETAINED),
        _member(baseline_churn_prob="0.3", baseline_mrr="500", outcome=CampaignOutcome.CHURNED),
    ]
    report = compute_performance(members, cost_per_customer=Decimal("10"))
    assert report.realized_revenue_saved == Decimal("200.00")  # only the retained member's MRR


def test_realized_cost_counts_only_contacted_members() -> None:
    members = [
        _member(
            baseline_churn_prob="0.3",
            baseline_mrr="100",
            outcome=CampaignOutcome.RETAINED,
            contacted=True,
        ),
        _member(
            baseline_churn_prob="0.3",
            baseline_mrr="100",
            outcome=CampaignOutcome.PENDING,
            contacted=False,
        ),
    ]
    report = compute_performance(members, cost_per_customer=Decimal("25"))
    assert report.realized_cost == Decimal("25.00")  # one contacted member x $25


def test_realized_roi_and_cost_per_retained() -> None:
    members = [
        _member(baseline_churn_prob="0.4", baseline_mrr="1000", outcome=CampaignOutcome.RETAINED),
    ]
    report = compute_performance(members, cost_per_customer=Decimal("100"))
    # revenue_saved=1000, cost=100 -> roi = (1000-100)/100 = 9.0
    assert report.realized_roi == pytest.approx(9.0)
    assert report.cost_per_retained == Decimal("100.00")
