"""Realized campaign performance: retention lift, realized ROI, cost per
retained customer (FR-CLL-02).

Pure function over a campaign's frozen member baselines and their recorded
outcomes — no I/O, fully unit-testable on fixtures.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from retainx.domain.entities import CampaignMember
from retainx.domain.enums import CampaignOutcome

_CENTS = Decimal("0.01")


@dataclass(frozen=True)
class PerformanceReport:
    total_members: int
    contacted_count: int
    retained_count: int
    churned_count: int
    pending_count: int
    excluded_count: int
    observed_retention_rate: float | None
    expected_retention_rate: float | None
    retention_lift: float | None
    realized_revenue_saved: Decimal
    realized_cost: Decimal
    realized_roi: float | None
    cost_per_retained: Decimal | None


def compute_performance(
    members: Sequence[CampaignMember], cost_per_customer: Decimal
) -> PerformanceReport:
    contacted = [m for m in members if m.contacted_at is not None]
    retained = [m for m in members if m.outcome is CampaignOutcome.RETAINED]
    churned = [m for m in members if m.outcome is CampaignOutcome.CHURNED]
    pending = [m for m in members if m.outcome is CampaignOutcome.PENDING]
    excluded = [m for m in members if m.outcome is CampaignOutcome.EXCLUDED]

    # "Decided" members are the ones with a counted outcome — pending/excluded
    # carry no signal about whether the campaign worked.
    decided = retained + churned
    observed_retention_rate = len(retained) / len(decided) if decided else None
    expected_retention_rate = (
        1.0 - float(sum((m.baseline_churn_prob for m in decided), Decimal("0")) / len(decided))
        if decided
        else None
    )
    retention_lift = (
        observed_retention_rate - expected_retention_rate
        if observed_retention_rate is not None and expected_retention_rate is not None
        else None
    )

    realized_revenue_saved = sum((m.baseline_mrr for m in retained), Decimal("0")).quantize(_CENTS)
    realized_cost = (cost_per_customer * len(contacted)).quantize(_CENTS)
    realized_roi = (
        float((realized_revenue_saved - realized_cost) / realized_cost)
        if realized_cost > 0
        else None
    )
    cost_per_retained = (realized_cost / len(retained)).quantize(_CENTS) if retained else None

    return PerformanceReport(
        total_members=len(members),
        contacted_count=len(contacted),
        retained_count=len(retained),
        churned_count=len(churned),
        pending_count=len(pending),
        excluded_count=len(excluded),
        observed_retention_rate=observed_retention_rate,
        expected_retention_rate=expected_retention_rate,
        retention_lift=retention_lift,
        realized_revenue_saved=realized_revenue_saved,
        realized_cost=realized_cost,
        realized_roi=realized_roi,
        cost_per_retained=cost_per_retained,
    )
