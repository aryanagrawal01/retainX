"""CopilotService: intent dispatch, grounded answers with citations,
cannot-answer for unmatched/empty-data questions, and RBAC (FR-COP)."""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

import pytest

from retainx.core.exceptions import CopilotCannotAnswerError
from retainx.domain.entities import (
    ActionCatalog,
    ChurnPrediction,
    ClvPrediction,
    HealthScore,
    SegmentMembership,
)
from retainx.domain.enums import (
    ActionCategory,
    HealthBand,
    RiskBand,
    Role,
    SegmentScheme,
)
from retainx.domain.read_models import CustomerUpsert
from retainx.features.campaigns.schemas import CohortFilterDTO, CreateCampaignRequest
from tests.factories import FIXED_NOW
from tests.harness import Harness


@pytest.fixture()
def harness() -> Harness:
    return Harness()


@pytest.fixture()
def analyst_ctx(harness: Harness):  # noqa: ANN201
    org = harness.seed_org()
    return harness.ctx_for(harness.seed_member(org, role=Role.ANALYST))


def _seed_customer_with_prediction(
    harness: Harness,
    org_id,
    ext: str,
    *,
    mrr: str = "100",
    probability: str = "0.6",  # noqa: ANN001
):
    harness.customers.upsert_batch(
        org_id, [CustomerUpsert(external_customer_id=ext, name=ext, mrr=Decimal(mrr))]
    )
    customer = harness.customers.get_by_external_id(org_id, ext)
    assert customer is not None
    harness.churn_predictions.add(
        ChurnPrediction(
            id=uuid4(),
            org_id=org_id,
            customer_id=customer.id,
            model_id=uuid4(),
            model_version=1,
            feature_set_version="fs_v1",
            feature_snapshot_id=uuid4(),
            scoring_run_id=uuid4(),
            predicted_at=FIXED_NOW,
            probability=Decimal(probability),
            predicted_churn=True,
            risk_band=RiskBand.HIGH,
            prediction_metadata={},
            confidence=Decimal("0.8"),
            shap_values=[],
            reason_codes=["usage_decline"],
        )
    )
    return customer.id


class TestRevenueAtRisk:
    def test_answers_from_latest_snapshot(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        _seed_customer_with_prediction(harness, analyst_ctx.org_id, "C1")
        harness.revenue_risk_service.compute_snapshot(analyst_ctx)

        answer = harness.copilot_service.ask(analyst_ctx, "How much revenue is at risk?")

        assert answer.intent == "revenue_at_risk"
        assert "$" in answer.answer
        assert answer.citations[0].metric == "revenue_risk_snapshot"

    def test_cannot_answer_without_a_snapshot(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        with pytest.raises(CopilotCannotAnswerError):
            harness.copilot_service.ask(analyst_ctx, "How much revenue is at risk?")


class TestTopAtRiskCustomers:
    def test_answers_from_at_risk_queue(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        _seed_customer_with_prediction(harness, analyst_ctx.org_id, "C1")
        answer = harness.copilot_service.ask(analyst_ctx, "Who are the top at-risk customers?")
        assert answer.intent == "top_at_risk_customers"
        assert "C1" in answer.answer


class TestChurnDrivers:
    def test_answers_from_org_drivers(self, harness: Harness, analyst_ctx) -> None:  # noqa: ANN001
        _seed_customer_with_prediction(harness, analyst_ctx.org_id, "C1")
        answer = harness.copilot_service.ask(analyst_ctx, "What's driving churn?")
        assert answer.intent == "churn_drivers"
        assert "usage" in answer.answer.lower()


class TestSegmentStats:
    def test_answers_from_segment_stats(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        harness.customers.upsert_batch(
            analyst_ctx.org_id,
            [CustomerUpsert(external_customer_id="C1", name="C1", mrr=Decimal("100"))],
        )
        customer = harness.customers.get_by_external_id(analyst_ctx.org_id, "C1")
        assert customer is not None
        segment = harness.segments.upsert(
            analyst_ctx.org_id, SegmentScheme.RFM, "Champions", None, {}
        )
        harness.segment_memberships.add(
            SegmentMembership(
                id=uuid4(),
                org_id=analyst_ctx.org_id,
                customer_id=customer.id,
                segment_id=segment.id,
                assigned_at=FIXED_NOW,
            )
        )
        answer = harness.copilot_service.ask(analyst_ctx, "How many customers per rfm segment?")
        assert answer.intent == "segment_stats"
        assert "Champions" in answer.answer


class TestCampaignPerformance:
    def test_answers_from_active_campaigns(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        admin_ctx = harness.ctx_for(
            harness.seed_member(harness.orgs.get(analyst_ctx.org_id), role=Role.ADMIN)
        )
        harness.action_catalog.add(
            ActionCatalog(
                id=uuid4(),
                org_id=analyst_ctx.org_id,
                code="email",
                name="Retention email",
                category=ActionCategory.TOUCH,
                default_cost=Decimal("5.00"),
                default_success_prob=Decimal("0.10000"),
                parameters_schema={},
                is_active=True,
            )
        )
        campaign = harness.campaign_service.create_campaign(
            admin_ctx,
            CreateCampaignRequest(
                name="Win-back",
                action_code="email",
                budget=Decimal("1000"),
                cost_per_customer=Decimal("10"),
                cohort_filter=CohortFilterDTO(),
            ),
        )
        harness.campaign_service.submit_for_approval(admin_ctx, campaign.id)
        harness.campaign_service.approve(admin_ctx, campaign.id)
        harness.campaign_service.activate(admin_ctx, campaign.id)

        answer = harness.copilot_service.ask(analyst_ctx, "How is our campaign performance?")
        assert answer.intent == "campaign_performance"
        assert "Win-back" in answer.answer

    def test_cannot_answer_without_campaigns(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        with pytest.raises(CopilotCannotAnswerError):
            harness.copilot_service.ask(analyst_ctx, "How is our campaign performance?")


class TestHealthDistribution:
    def test_answers_from_health_scores(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        harness.customers.upsert_batch(
            analyst_ctx.org_id,
            [CustomerUpsert(external_customer_id="C1", name="C1", mrr=Decimal("100"))],
        )
        customer = harness.customers.get_by_external_id(analyst_ctx.org_id, "C1")
        assert customer is not None
        harness.health_scores.add(
            HealthScore(
                id=uuid4(),
                org_id=analyst_ctx.org_id,
                customer_id=customer.id,
                computed_at=FIXED_NOW,
                score=Decimal("70.00"),
                band=HealthBand.HEALTHY,
                pillar_breakdown={},
            )
        )
        answer = harness.copilot_service.ask(
            analyst_ctx, "What's our customer health distribution?"
        )
        assert answer.intent == "health_distribution"
        assert answer.citations[0].as_of == FIXED_NOW


class TestClvRankings:
    def test_answers_from_clv_predictions(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        harness.customers.upsert_batch(
            analyst_ctx.org_id,
            [CustomerUpsert(external_customer_id="C1", name="Acme", mrr=Decimal("100"))],
        )
        customer = harness.customers.get_by_external_id(analyst_ctx.org_id, "C1")
        assert customer is not None
        harness.clv_predictions.add(
            ClvPrediction(
                id=uuid4(),
                org_id=analyst_ctx.org_id,
                customer_id=customer.id,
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
        answer = harness.copilot_service.ask(analyst_ctx, "Who are our most valuable customers?")
        assert answer.intent == "clv_rankings"
        assert "Acme" in answer.answer


class TestUnsupportedQuestions:
    def test_cannot_answer_gibberish(self, harness: Harness, analyst_ctx) -> None:  # noqa: ANN001
        with pytest.raises(CopilotCannotAnswerError):
            harness.copilot_service.ask(analyst_ctx, "What's the weather today?")

    def test_supported_questions_list(self, harness: Harness, analyst_ctx) -> None:  # noqa: ANN001
        questions = harness.copilot_service.list_supported_questions(analyst_ctx)
        assert len(questions) == 7
        assert {q.intent for q in questions} == {
            "revenue_at_risk",
            "top_at_risk_customers",
            "churn_drivers",
            "segment_stats",
            "campaign_performance",
            "health_distribution",
            "clv_rankings",
        }


class TestGuards:
    @pytest.mark.parametrize("role", list(Role))
    def test_every_role_can_ask(self, harness: Harness, role: Role) -> None:
        org = harness.seed_org()
        ctx = harness.ctx_for(harness.seed_member(org, role=role))
        # Must not raise PermissionDeniedError for any role, even if the
        # underlying data doesn't exist yet (cannot-answer is a different,
        # expected outcome from an actual permission denial).
        with pytest.raises(CopilotCannotAnswerError):
            harness.copilot_service.ask(ctx, "How much revenue is at risk?")


def test_copilot_ask_is_not_gated_more_tightly_than_the_matrix(harness: Harness) -> None:
    org = harness.seed_org()
    readonly_ctx = harness.ctx_for(harness.seed_member(org, role=Role.READONLY))
    # Read-only can still ask, even though it can't run computations.
    with pytest.raises(CopilotCannotAnswerError):
        harness.copilot_service.ask(readonly_ctx, "How much revenue is at risk?")
    assert not harness.audit_repo.has_action(org.id, "permission.denied")


class TestMetrics:
    """ARCHITECTURE.md section 24: the Copilot answer/cannot-answer ratio
    is one of the System Health panel's counters."""

    def test_answered_question_records_copilot_answered(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        admin_ctx = harness.ctx_for(
            harness.seed_member(harness.orgs.get(analyst_ctx.org_id), role=Role.ADMIN)
        )
        _seed_customer_with_prediction(harness, analyst_ctx.org_id, "C1")

        harness.copilot_service.ask(analyst_ctx, "What's driving churn?")

        health = harness.metrics_service.get_system_health(admin_ctx)
        by_name = {c.metric_name: c for c in health.counters}
        assert by_name["copilot_answered"].count == 1
        assert "copilot_cannot_answer" not in by_name

    def test_cannot_answer_records_copilot_cannot_answer(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        admin_ctx = harness.ctx_for(
            harness.seed_member(harness.orgs.get(analyst_ctx.org_id), role=Role.ADMIN)
        )

        with pytest.raises(CopilotCannotAnswerError):
            harness.copilot_service.ask(analyst_ctx, "What's the weather today?")

        health = harness.metrics_service.get_system_health(admin_ctx)
        by_name = {c.metric_name: c for c in health.counters}
        assert by_name["copilot_cannot_answer"].count == 1
        assert "copilot_answered" not in by_name
