"""Copilot metric resolvers (ARCHITECTURE.md section 16.3): one pure
function per intent, each taking data ``CopilotService`` already fetched
from another service's read-only accessor and returning a rendered answer
plus its citation(s) — or raising ``CopilotCannotAnswerError`` when the org
has no computed data for that metric yet (FR-COP-03). No I/O here; every
function is fully unit-testable on hand-built DTOs.
"""

from __future__ import annotations

from datetime import datetime

from retainx.core.exceptions import CopilotCannotAnswerError
from retainx.features.campaigns.schemas import CampaignDTO, CampaignPerformanceDTO
from retainx.features.churn.schemas import ChurnPredictionDTO
from retainx.features.clv.schemas import ClvRankingDTO
from retainx.features.copilot.schemas import CitationDTO
from retainx.features.customers.schemas import CustomerDTO
from retainx.features.health.schemas import HealthDistributionDTO
from retainx.features.revenue_risk.schemas import AtRiskDollarDTO, RevenueRiskDTO
from retainx.features.root_cause.schemas import CustomerRootCauseDTO, DriverAggregateDTO
from retainx.features.segmentation.schemas import SegmentSchemeStatsDTO

Answer = tuple[str, tuple[CitationDTO, ...]]


def resolve_revenue_at_risk(
    snapshot: RevenueRiskDTO | None,
    breakdown: dict[str, float] | None,
    dimension: str | None,
) -> Answer:
    if snapshot is None:
        raise CopilotCannotAnswerError(
            "revenue at risk",
            "a revenue-at-risk snapshot (compute one from the Revenue at Risk page)",
        )
    text = (
        f"Revenue at risk is ${snapshot.mrr_at_risk:,.0f} MRR "
        f"(${snapshot.arr_at_risk:,.0f} ARR)."
    )
    if dimension and breakdown:
        top = sorted(breakdown.items(), key=lambda kv: kv[1], reverse=True)[:3]
        if top:
            text += f" Top {dimension}s: " + ", ".join(f"{k} (${v:,.0f})" for k, v in top) + "."
    citations = (CitationDTO(metric="revenue_risk_snapshot", as_of=snapshot.computed_at),)
    return text, citations


def resolve_top_at_risk_customers(queue: list[AtRiskDollarDTO], as_of: datetime | None) -> Answer:
    if not queue:
        raise CopilotCannotAnswerError(
            "at-risk customers", "churn predictions (score customers for churn first)"
        )
    lines = [
        f"{r.name}: ${r.mrr_at_risk:,.0f} at risk ({r.probability:.0%} churn probability)"
        for r in queue
    ]
    text = f"Top {len(queue)} at-risk customers: " + "; ".join(lines) + "."
    citations = (CitationDTO(metric="revenue_at_risk_queue", as_of=as_of),)
    return text, citations


def resolve_churn_drivers(drivers: list[DriverAggregateDTO], as_of: datetime | None) -> Answer:
    if not drivers:
        raise CopilotCannotAnswerError(
            "churn drivers", "churn predictions with reason codes (score customers for churn first)"
        )
    top = drivers[:5]
    lines = [f"{d.label} ({d.customer_count} customers, {d.share:.0%})" for d in top]
    text = "Top churn drivers: " + "; ".join(lines) + "."
    citations = (CitationDTO(metric="root_cause_drivers", as_of=as_of),)
    return text, citations


def resolve_segment_stats(stats: SegmentSchemeStatsDTO) -> Answer:
    if not stats.segments:
        raise CopilotCannotAnswerError(
            "segment stats",
            f"a {stats.scheme.value} segmentation run (compute it from the Segments page)",
        )
    lines = [f"{s.name}: {s.customer_count}" for s in stats.segments]
    text = (
        f"{stats.scheme.value.upper()} segments ({stats.total_customers} customers total): "
        + "; ".join(lines)
        + "."
    )
    citations = (CitationDTO(metric=f"segment_stats:{stats.scheme.value}", as_of=None),)
    return text, citations


def resolve_campaign_performance(
    campaigns: list[CampaignDTO], performances: list[CampaignPerformanceDTO]
) -> Answer:
    if not campaigns:
        raise CopilotCannotAnswerError(
            "campaign performance", "at least one campaign (create one from the Campaigns page)"
        )
    lines = []
    for campaign, perf in zip(campaigns, performances, strict=True):
        roi = (
            f"{perf.realized_roi:.0%} ROI" if perf.realized_roi is not None else "ROI not yet known"
        )
        lines.append(
            f"{campaign.name} ({campaign.status.value}): {perf.retained_count} retained, "
            f"{perf.churned_count} churned, {roi}"
        )
    text = "Campaign performance: " + "; ".join(lines) + "."
    citations = (CitationDTO(metric="campaign_performance", as_of=None),)
    return text, citations


def resolve_health_distribution(distribution: HealthDistributionDTO) -> Answer:
    if distribution.total == 0:
        raise CopilotCannotAnswerError(
            "health distribution", "computed health scores (run health scoring first)"
        )
    lines = [f"{band}: {count}" for band, count in sorted(distribution.by_band.items())]
    text = f"Health distribution ({distribution.total} customers): " + "; ".join(lines) + "."
    citations = (CitationDTO(metric="health_distribution", as_of=distribution.computed_at),)
    return text, citations


def resolve_clv_rankings(rankings: list[ClvRankingDTO], as_of: datetime | None) -> Answer:
    if not rankings:
        raise CopilotCannotAnswerError(
            "CLV rankings", "CLV predictions (compute CLV from the CLV page)"
        )
    lines = [f"{r.name}: ${r.retention_value:,.0f} retention value" for r in rankings]
    text = f"Top {len(rankings)} customers by lifetime value: " + "; ".join(lines) + "."
    citations = (CitationDTO(metric="clv_rankings", as_of=as_of),)
    return text, citations


def resolve_customer_explanation(
    customer: CustomerDTO,
    prediction: ChurnPredictionDTO | None,
    root_cause: CustomerRootCauseDTO | None,
) -> Answer:
    if prediction is None:
        raise CopilotCannotAnswerError(
            f"why {customer.name} is at risk",
            "a churn prediction for this customer (score customers for churn first)",
        )
    text = (
        f"{customer.name} has a {prediction.probability:.0%} churn probability "
        f"({prediction.risk_band.value} risk), ${customer.mrr:,.0f} MRR."
    )
    if root_cause is not None and root_cause.causes:
        top = root_cause.causes[:3]
        reasons = "; ".join(f"{c.label} ({c.contribution:+.2f})" for c in top)
        text += f" Top contributing factors: {reasons}."
    citations = (
        CitationDTO(
            metric="churn_prediction",
            as_of=prediction.predicted_at,
            model_version=prediction.model_version,
        ),
    )
    return text, citations
