"""PDF rendering for the four report types: valid PDF bytes on hand-built
DTOs, including the empty/no-data path for each section (FR-REP-01/02)."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from retainx.domain.enums import CampaignOutcome, CampaignStatus, CustomerStatus, RiskBand
from retainx.features.campaigns.schemas import CampaignDTO, CampaignPerformanceDTO
from retainx.features.churn.schemas import ChurnPredictionDTO
from retainx.features.clv.schemas import ClvPredictionDTO
from retainx.features.customers.schemas import (
    CampaignHistoryEntryDTO,
    Customer360DTO,
    CustomerDTO,
)
from retainx.features.health.schemas import HealthDistributionDTO
from retainx.features.reports.pdf import (
    build_board_report,
    build_campaign_report,
    build_customer_report,
    build_executive_report,
)
from retainx.features.revenue_risk.schemas import RevenueRiskDTO
from retainx.features.root_cause.schemas import DriverAggregateDTO

NOW = datetime(2026, 7, 25, 12, 0, tzinfo=UTC)


def _revenue_risk() -> RevenueRiskDTO:
    return RevenueRiskDTO(
        id=uuid4(), computed_at=NOW, mrr_at_risk=1000.0, arr_at_risk=12000.0, breakdown={}
    )


def _health_distribution(total: int = 10) -> HealthDistributionDTO:
    return HealthDistributionDTO(
        by_band={"healthy": total // 2, "warning": total - total // 2}, total=total, computed_at=NOW
    )


def _drivers() -> list[DriverAggregateDTO]:
    return [
        DriverAggregateDTO(
            reason_code="usage_decline", label="Usage decline", customer_count=5, share=0.5
        )
    ]


def _campaign() -> CampaignDTO:
    return CampaignDTO(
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


def _performance() -> CampaignPerformanceDTO:
    return CampaignPerformanceDTO(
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


def test_executive_report_with_data_is_valid_pdf() -> None:
    data = build_executive_report(
        org_name="Acme",
        generated_at=NOW,
        data_as_of=NOW,
        revenue_risk=_revenue_risk(),
        health_distribution=_health_distribution(),
        drivers=_drivers(),
        campaigns=[(_campaign(), _performance())],
    )
    assert data[:5] == b"%PDF-"


def test_executive_report_with_no_data_is_still_valid_pdf() -> None:
    data = build_executive_report(
        org_name="Acme",
        generated_at=NOW,
        data_as_of=NOW,
        revenue_risk=None,
        health_distribution=_health_distribution(total=0),
        drivers=[],
        campaigns=[],
    )
    assert data[:5] == b"%PDF-"


def test_board_report_with_trend_is_valid_pdf() -> None:
    data = build_board_report(
        org_name="Acme",
        generated_at=NOW,
        data_as_of=NOW,
        revenue_risk=_revenue_risk(),
        revenue_trend=[_revenue_risk(), _revenue_risk()],
        health_distribution=_health_distribution(),
        drivers=_drivers(),
        campaigns=[(_campaign(), _performance())],
    )
    assert data[:5] == b"%PDF-"


def test_campaign_report_is_valid_pdf() -> None:
    data = build_campaign_report(
        generated_at=NOW, data_as_of=NOW, campaign=_campaign(), performance=_performance()
    )
    assert data[:5] == b"%PDF-"


def _customer_view(*, with_enrichment: bool) -> Customer360DTO:
    profile = CustomerDTO(
        id=uuid4(),
        external_customer_id="C1",
        name="Acme Customer",
        email=None,
        phone=None,
        region="EMEA",
        country=None,
        product="Core",
        plan=None,
        signup_date=None,
        mrr=100.0,
        contract_end_date=None,
        status=CustomerStatus.ACTIVE,
        churned_at=None,
        attributes={},
    )
    if not with_enrichment:
        return Customer360DTO(
            profile=profile,
            health_trend=[],
            latest_prediction=None,
            root_cause=None,
            latest_clv=None,
            timeline=[],
            recommendations=[],
            campaign_history=[],
        )
    prediction = ChurnPredictionDTO(
        id=uuid4(),
        customer_id=profile.id,
        model_id=uuid4(),
        model_version=1,
        feature_set_version="fs_v1",
        feature_snapshot_id=uuid4(),
        scoring_run_id=uuid4(),
        predicted_at=NOW,
        probability=0.6,
        predicted_churn=True,
        risk_band=RiskBand.HIGH,
        metadata={},
        confidence=0.8,
        shap_values=[],
        reason_codes=["usage_decline"],
    )
    clv = ClvPredictionDTO(
        id=uuid4(),
        customer_id=profile.id,
        model_id=None,
        predicted_at=NOW,
        expected_revenue_12m=1200.0,
        expected_revenue_24m=2000.0,
        expected_profit_12m=840.0,
        expected_lifespan_months=18.0,
        retention_value=780.0,
        method="heuristic",
    )
    history = CampaignHistoryEntryDTO(
        campaign_id=uuid4(),
        campaign_name="Win-back",
        campaign_status=CampaignStatus.ACTIVE,
        contacted_at=NOW,
        outcome=CampaignOutcome.RETAINED,
        outcome_recorded_at=NOW,
    )
    return Customer360DTO(
        profile=profile,
        health_trend=[],
        latest_prediction=prediction,
        root_cause=None,
        latest_clv=clv,
        timeline=[],
        recommendations=[],
        campaign_history=[history],
    )


def test_customer_report_with_enrichment_is_valid_pdf() -> None:
    data = build_customer_report(
        generated_at=NOW, data_as_of=NOW, view=_customer_view(with_enrichment=True)
    )
    assert data[:5] == b"%PDF-"


def test_customer_report_without_enrichment_is_still_valid_pdf() -> None:
    data = build_customer_report(
        generated_at=NOW, data_as_of=NOW, view=_customer_view(with_enrichment=False)
    )
    assert data[:5] == b"%PDF-"
