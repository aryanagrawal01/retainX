"""CustomerService reads: list, detail, stats, filters, Customer 360, RBAC."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest

from retainx.core.exceptions import NotFoundError
from retainx.core.pagination import PageRequest
from retainx.domain.entities import (
    ActionCatalog,
    Campaign,
    CampaignMember,
    ChurnPrediction,
    ClvPrediction,
    HealthScore,
    Recommendation,
)
from retainx.domain.enums import (
    ActionCategory,
    CampaignOutcome,
    CampaignStatus,
    CustomerStatus,
    HealthBand,
    RecommendationStatus,
    RiskBand,
    Role,
)
from retainx.domain.read_models import CustomerFilter, CustomerUpsert, TimelineEntry
from tests.factories import FIXED_NOW
from tests.harness import Harness


@pytest.fixture()
def harness() -> Harness:
    return Harness()


def _seed(harness: Harness, org_id, rows: list[CustomerUpsert]) -> None:  # noqa: ANN001
    harness.customers.upsert_batch(org_id, rows)


def _upsert(ext: str, name: str, **kwargs) -> CustomerUpsert:  # noqa: ANN003
    return CustomerUpsert(
        external_customer_id=ext, name=name, mrr=kwargs.pop("mrr", Decimal("100")), **kwargs
    )


class TestList:
    def test_list_and_stats(self, harness: Harness) -> None:
        org = harness.seed_org()
        ctx = harness.ctx_for(harness.seed_member(org, role=Role.READONLY))
        _seed(
            harness,
            org.id,
            [
                _upsert("C1", "Acme", status=CustomerStatus.ACTIVE),
                _upsert("C2", "Globex", status=CustomerStatus.CHURNED),
                _upsert("C3", "Initech", status=CustomerStatus.ACTIVE),
            ],
        )
        stats = harness.customer_service.stats(ctx)
        assert stats.total == 3
        assert stats.by_status["active"] == 2
        assert stats.by_status["churned"] == 1

        page = harness.customer_service.list_customers(ctx, CustomerFilter(), PageRequest())
        assert page.total == 3

    def test_filter_by_status(self, harness: Harness) -> None:
        org = harness.seed_org()
        ctx = harness.ctx_for(harness.seed_member(org, role=Role.ANALYST))
        _seed(
            harness,
            org.id,
            [
                _upsert("C1", "Acme", status=CustomerStatus.ACTIVE),
                _upsert("C2", "Globex", status=CustomerStatus.CHURNED),
            ],
        )
        page = harness.customer_service.list_customers(
            ctx, CustomerFilter(status=CustomerStatus.CHURNED), PageRequest()
        )
        assert page.total == 1
        assert page.items[0].name == "Globex"

    def test_search_by_name(self, harness: Harness) -> None:
        org = harness.seed_org()
        ctx = harness.ctx_for(harness.seed_member(org, role=Role.ANALYST))
        _seed(harness, org.id, [_upsert("C1", "Acme"), _upsert("C2", "Globex")])
        page = harness.customer_service.list_customers(
            ctx, CustomerFilter(query="glob"), PageRequest()
        )
        assert page.total == 1
        assert page.items[0].external_customer_id == "C2"


class TestDetail:
    def test_get_customer(self, harness: Harness) -> None:
        org = harness.seed_org()
        ctx = harness.ctx_for(harness.seed_member(org, role=Role.EXECUTIVE))
        _seed(harness, org.id, [_upsert("C1", "Acme", region="EMEA")])
        customer_id = harness.customers.get_by_external_id(org.id, "C1").id  # type: ignore[union-attr]
        dto = harness.customer_service.get_customer(ctx, customer_id)
        assert dto.name == "Acme"
        assert dto.region == "EMEA"

    def test_missing_customer_not_found(self, harness: Harness) -> None:
        org = harness.seed_org()
        ctx = harness.ctx_for(harness.seed_member(org, role=Role.ANALYST))
        with pytest.raises(NotFoundError):
            harness.customer_service.get_customer(ctx, uuid4())

    def test_cross_org_customer_not_found(self, harness: Harness) -> None:
        org_a = harness.seed_org()
        org_b = harness.seed_org()
        ctx_a = harness.ctx_for(harness.seed_member(org_a, role=Role.ANALYST))
        _seed(harness, org_b.id, [_upsert("C1", "Foreign")])
        foreign_id = harness.customers.get_by_external_id(org_b.id, "C1").id  # type: ignore[union-attr]
        with pytest.raises(NotFoundError):
            harness.customer_service.get_customer(ctx_a, foreign_id)


def test_customer_view_allowed_for_every_role(harness: Harness) -> None:
    org = harness.seed_org()
    _seed(harness, org.id, [_upsert("C1", "Acme")])
    for role in Role:
        ctx = harness.ctx_for(harness.seed_member(org, role=role))
        # Must not raise for any role (CUSTOMER_VIEW = all roles).
        harness.customer_service.stats(ctx)


class TestCustomer360:
    def test_missing_customer_not_found(self, harness: Harness) -> None:
        org = harness.seed_org()
        ctx = harness.ctx_for(harness.seed_member(org, role=Role.ANALYST))
        with pytest.raises(NotFoundError):
            harness.customer_service.get_customer_360(ctx, uuid4())

    def test_empty_enrichment_returns_empty_lists_and_none(self, harness: Harness) -> None:
        org = harness.seed_org()
        ctx = harness.ctx_for(harness.seed_member(org, role=Role.ANALYST))
        _seed(harness, org.id, [_upsert("C1", "Acme")])
        customer_id = harness.customers.get_by_external_id(org.id, "C1").id  # type: ignore[union-attr]

        result = harness.customer_service.get_customer_360(ctx, customer_id)

        assert result.profile.name == "Acme"
        assert result.health_trend == []
        assert result.latest_prediction is None
        assert result.root_cause is None
        assert result.latest_clv is None
        assert result.timeline == []
        assert result.recommendations == []
        assert result.campaign_history == []

    def test_full_customer_360_assembles_every_panel(self, harness: Harness) -> None:
        org = harness.seed_org()
        ctx = harness.ctx_for(harness.seed_member(org, role=Role.ANALYST))
        _seed(harness, org.id, [_upsert("C1", "Acme")])
        customer_id = harness.customers.get_by_external_id(org.id, "C1").id  # type: ignore[union-attr]

        harness.health_scores.add(
            HealthScore(
                id=uuid4(),
                org_id=org.id,
                customer_id=customer_id,
                computed_at=FIXED_NOW,
                score=Decimal("72.50"),
                band=HealthBand.HEALTHY,
                pillar_breakdown={},
            )
        )

        harness.churn_predictions.add(
            ChurnPrediction(
                id=uuid4(),
                org_id=org.id,
                customer_id=customer_id,
                model_id=uuid4(),
                model_version=1,
                feature_set_version="fs_v1",
                feature_snapshot_id=uuid4(),
                scoring_run_id=uuid4(),
                predicted_at=FIXED_NOW,
                probability=Decimal("0.65"),
                predicted_churn=True,
                risk_band=RiskBand.HIGH,
                prediction_metadata={},
                confidence=Decimal("0.80"),
                shap_values=[{"feature": "recency_days", "value": 300, "shap": 1.2}],
                reason_codes=["usage_decline"],
            )
        )

        harness.clv_predictions.add(
            ClvPrediction(
                id=uuid4(),
                org_id=org.id,
                customer_id=customer_id,
                model_id=None,
                predicted_at=FIXED_NOW,
                expected_revenue_12m=Decimal("1200.00"),
                expected_revenue_24m=Decimal("2000.00"),
                expected_profit_12m=Decimal("840.00"),
                expected_lifespan_months=Decimal("18.0"),
                retention_value=Decimal("780.00"),
                method="heuristic",
            )
        )

        harness.customer_timeline.add(
            customer_id,
            TimelineEntry(
                kind="support_ticket",
                occurred_at=datetime(2026, 7, 1, tzinfo=UTC),
                summary="Ticket (high) — billing",
                detail={"severity": "high"},
            ),
        )

        action = ActionCatalog(
            id=uuid4(),
            org_id=org.id,
            code="email",
            name="Retention email",
            category=ActionCategory.TOUCH,
            default_cost=Decimal("5.00"),
            default_success_prob=Decimal("0.10000"),
            parameters_schema={},
            is_active=True,
        )
        harness.action_catalog.add(action)
        harness.recommendations.add_batch(
            [
                Recommendation(
                    id=uuid4(),
                    org_id=org.id,
                    customer_id=customer_id,
                    churn_prediction_id=uuid4(),
                    action_id=action.id,
                    rank=1,
                    rationale="Because usage is declining.",
                    reason_codes=["usage_decline"],
                    success_probability=Decimal("0.10000"),
                    estimated_cost=Decimal("5.00"),
                    expected_value_saved=Decimal("78.00"),
                    applied_rules=[],
                    status=RecommendationStatus.PROPOSED,
                    generated_at=FIXED_NOW,
                )
            ]
        )

        campaign = Campaign(
            id=uuid4(),
            org_id=org.id,
            name="Win-back",
            objective=None,
            action_id=action.id,
            action_params={},
            cohort_filter={},
            budget=Decimal("1000.00"),
            cost_per_customer=Decimal("10.00"),
            status=CampaignStatus.ACTIVE,
            owner_id=ctx.user_id,
        )
        harness.campaigns.add(campaign)
        harness.campaign_members.add_batch(
            [
                CampaignMember(
                    id=uuid4(),
                    org_id=org.id,
                    campaign_id=campaign.id,
                    customer_id=customer_id,
                    baseline_churn_prob=Decimal("0.65000"),
                    baseline_mrr=Decimal("100.00"),
                    outcome=CampaignOutcome.PENDING,
                )
            ]
        )

        result = harness.customer_service.get_customer_360(ctx, customer_id)

        assert len(result.health_trend) == 1
        assert result.health_trend[0].score == pytest.approx(72.50)

        assert result.latest_prediction is not None
        assert result.latest_prediction.probability == pytest.approx(0.65)

        assert result.root_cause is not None
        assert result.root_cause.causes[0].reason_code == "usage_decline"

        assert result.latest_clv is not None
        assert result.latest_clv.retention_value == pytest.approx(780.00)

        assert len(result.timeline) == 1
        assert result.timeline[0].kind == "support_ticket"

        assert len(result.recommendations) == 1
        assert result.recommendations[0].action_code == "email"

        assert len(result.campaign_history) == 1
        assert result.campaign_history[0].campaign_name == "Win-back"
        assert result.campaign_history[0].outcome is CampaignOutcome.PENDING
