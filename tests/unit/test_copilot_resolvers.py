"""Copilot resolvers: rendered answer + citations on hand-built DTOs, and
cannot-answer behavior when the underlying data doesn't exist yet (FR-COP-03)."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from retainx.core.exceptions import CopilotCannotAnswerError
from retainx.domain.enums import CampaignStatus, RiskBand, SegmentScheme
from retainx.features.campaigns.schemas import CampaignDTO, CampaignPerformanceDTO
from retainx.features.clv.schemas import ClvRankingDTO
from retainx.features.copilot.resolvers import (
    resolve_campaign_performance,
    resolve_churn_drivers,
    resolve_clv_rankings,
    resolve_health_distribution,
    resolve_revenue_at_risk,
    resolve_segment_stats,
    resolve_top_at_risk_customers,
)
from retainx.features.health.schemas import HealthDistributionDTO
from retainx.features.revenue_risk.schemas import AtRiskDollarDTO, RevenueRiskDTO
from retainx.features.root_cause.schemas import DriverAggregateDTO
from retainx.features.segmentation.schemas import SegmentSchemeStatsDTO, SegmentStatDTO

NOW = datetime(2026, 7, 25, 12, 0, tzinfo=UTC)


def _revenue_risk_dto(**overrides: object) -> RevenueRiskDTO:
    defaults: dict[str, object] = dict(
        id=uuid4(),
        computed_at=NOW,
        mrr_at_risk=5000.0,
        arr_at_risk=60000.0,
        breakdown={"region": {"EMEA": 3000.0, "NA": 2000.0}},
    )
    defaults.update(overrides)
    return RevenueRiskDTO(**defaults)  # type: ignore[arg-type]


class TestRevenueAtRisk:
    def test_answer_includes_mrr_and_arr(self) -> None:
        text, citations = resolve_revenue_at_risk(_revenue_risk_dto(), None, None)
        assert "$5,000" in text
        assert "$60,000" in text
        assert citations[0].metric == "revenue_risk_snapshot"
        assert citations[0].as_of == NOW

    def test_answer_includes_breakdown_when_dimension_given(self) -> None:
        text, _ = resolve_revenue_at_risk(
            _revenue_risk_dto(), {"EMEA": 3000.0, "NA": 2000.0}, "region"
        )
        assert "EMEA" in text

    def test_cannot_answer_without_snapshot(self) -> None:
        with pytest.raises(CopilotCannotAnswerError):
            resolve_revenue_at_risk(None, None, None)


class TestTopAtRiskCustomers:
    def test_answer_lists_customers(self) -> None:
        queue = [
            AtRiskDollarDTO(
                customer_id=uuid4(),
                external_customer_id="C1",
                name="Acme",
                mrr=1000.0,
                probability=0.6,
                mrr_at_risk=600.0,
                risk_band=RiskBand.HIGH,
            )
        ]
        text, citations = resolve_top_at_risk_customers(queue, NOW)
        assert "Acme" in text
        assert "$600" in text
        assert citations[0].as_of == NOW

    def test_cannot_answer_with_empty_queue(self) -> None:
        with pytest.raises(CopilotCannotAnswerError):
            resolve_top_at_risk_customers([], None)


class TestChurnDrivers:
    def test_answer_lists_top_drivers(self) -> None:
        drivers = [
            DriverAggregateDTO(
                reason_code="usage_decline", label="Usage decline", customer_count=10, share=0.5
            ),
            DriverAggregateDTO(
                reason_code="late_payments", label="Late payments", customer_count=5, share=0.25
            ),
        ]
        text, citations = resolve_churn_drivers(drivers, NOW)
        assert "Usage decline" in text
        assert citations[0].metric == "root_cause_drivers"

    def test_cannot_answer_with_no_drivers(self) -> None:
        with pytest.raises(CopilotCannotAnswerError):
            resolve_churn_drivers([], None)


class TestSegmentStats:
    def test_answer_lists_segments(self) -> None:
        stats = SegmentSchemeStatsDTO(
            scheme=SegmentScheme.RFM,
            total_customers=20,
            segments=(SegmentStatDTO(name="Champions", description=None, customer_count=8),),
        )
        text, citations = resolve_segment_stats(stats)
        assert "Champions" in text
        assert "20" in text
        assert citations[0].metric == "segment_stats:rfm"

    def test_cannot_answer_with_no_segments(self) -> None:
        stats = SegmentSchemeStatsDTO(scheme=SegmentScheme.RFM, total_customers=0, segments=())
        with pytest.raises(CopilotCannotAnswerError):
            resolve_segment_stats(stats)


def _campaign_dto(**overrides: object) -> CampaignDTO:
    defaults: dict[str, object] = dict(
        id=uuid4(),
        name="Win-back",
        objective=None,
        action_code="email",
        action_name="Retention email",
        action_params={},
        cohort_filter={},
        budget=1000.0,
        cost_per_customer=10.0,
        status=CampaignStatus.ACTIVE,
        owner_id=uuid4(),
        approver_id=None,
        approval_note=None,
        starts_at=None,
        ends_at=None,
        observation_window_days=90,
        simulation_id=None,
        member_count=5,
        created_at=NOW,
    )
    defaults.update(overrides)
    return CampaignDTO(**defaults)  # type: ignore[arg-type]


def _campaign_perf_dto(**overrides: object) -> CampaignPerformanceDTO:
    defaults: dict[str, object] = dict(
        campaign_id=uuid4(),
        total_members=5,
        contacted_count=5,
        retained_count=3,
        churned_count=2,
        pending_count=0,
        excluded_count=0,
        observed_retention_rate=0.6,
        expected_retention_rate=0.4,
        retention_lift=0.2,
        realized_revenue_saved=300.0,
        realized_cost=50.0,
        realized_roi=5.0,
        cost_per_retained=16.67,
    )
    defaults.update(overrides)
    return CampaignPerformanceDTO(**defaults)  # type: ignore[arg-type]


class TestCampaignPerformance:
    def test_answer_lists_campaigns(self) -> None:
        text, citations = resolve_campaign_performance([_campaign_dto()], [_campaign_perf_dto()])
        assert "Win-back" in text
        assert "500%" in text or "5" in text
        assert citations[0].metric == "campaign_performance"

    def test_cannot_answer_with_no_campaigns(self) -> None:
        with pytest.raises(CopilotCannotAnswerError):
            resolve_campaign_performance([], [])


class TestHealthDistribution:
    def test_answer_lists_bands(self) -> None:
        distribution = HealthDistributionDTO(
            by_band={"healthy": 10, "warning": 5}, total=15, computed_at=NOW
        )
        text, citations = resolve_health_distribution(distribution)
        assert "15" in text
        assert citations[0].as_of == NOW

    def test_cannot_answer_with_zero_total(self) -> None:
        distribution = HealthDistributionDTO(by_band={}, total=0, computed_at=None)
        with pytest.raises(CopilotCannotAnswerError):
            resolve_health_distribution(distribution)


class TestClvRankings:
    def test_answer_lists_customers(self) -> None:
        rankings = [
            ClvRankingDTO(
                customer_id=uuid4(),
                external_customer_id="C1",
                name="Acme",
                retention_value=780.0,
                expected_revenue_12m=1200.0,
                method="heuristic",
            )
        ]
        text, citations = resolve_clv_rankings(rankings, NOW)
        assert "Acme" in text
        assert "$780" in text
        assert citations[0].metric == "clv_rankings"

    def test_cannot_answer_with_no_rankings(self) -> None:
        with pytest.raises(CopilotCannotAnswerError):
            resolve_clv_rankings([], None)
