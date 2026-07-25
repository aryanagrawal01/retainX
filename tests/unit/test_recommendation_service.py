"""RecommendationService: candidate generation, ranking, business-rule
filtering, accept/dismiss, RBAC (FR-REC)."""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from retainx.core.exceptions import NotFoundError, PermissionDeniedError
from retainx.domain.entities import ChurnPrediction
from retainx.domain.enums import RecommendationStatus, RiskBand, Role, RuleEffect
from retainx.domain.read_models import CustomerUpsert
from retainx.features.business_rules.schemas import CreateRuleRequest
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
    org_id: UUID,
    ext: str = "C1",
    reason_codes: tuple[str, ...] = ("usage_decline",),
    risk_band: RiskBand = RiskBand.HIGH,
) -> UUID:
    harness.customers.upsert_batch(
        org_id, [CustomerUpsert(external_customer_id=ext, name=ext, mrr=Decimal("100"))]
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
            probability=Decimal("0.70"),
            predicted_churn=True,
            risk_band=risk_band,
            prediction_metadata={},
            confidence=Decimal("0.60"),
            shap_values=[],
            reason_codes=list(reason_codes),
        )
    )
    return customer.id


class TestGeneration:
    def test_no_prediction_returns_empty(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        harness.customers.upsert_batch(
            analyst_ctx.org_id,
            [CustomerUpsert(external_customer_id="NP", name="NP", mrr=Decimal("100"))],
        )
        customer = harness.customers.get_by_external_id(analyst_ctx.org_id, "NP")
        assert customer is not None
        recs = harness.recommendation_service.generate_for_customer(analyst_ctx, customer.id)
        assert recs == []

    def test_generates_ranked_recommendations_cheapest_first_with_no_clv(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        # With no CLV prediction, retention_value defaults to 0, so every
        # candidate's expected_net = -cost -> ranking is ascending cost.
        cust_id = _seed_customer_with_prediction(harness, analyst_ctx.org_id)
        recs = harness.recommendation_service.generate_for_customer(analyst_ctx, cust_id)
        assert [r.action_code for r in recs] == [
            "education_campaign",
            "free_trial",
            "dedicated_manager",
        ]
        assert [r.rank for r in recs] == [1, 2, 3]
        assert all(r.status is RecommendationStatus.PROPOSED for r in recs)
        assert harness.audit_repo.has_action(analyst_ctx.org_id, "recommendations.generated")

    def test_regenerating_supersedes_the_previous_batch(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        cust_id = _seed_customer_with_prediction(harness, analyst_ctx.org_id)
        harness.recommendation_service.generate_for_customer(analyst_ctx, cust_id)
        harness.recommendation_service.generate_for_customer(analyst_ctx, cust_id)
        statuses = [r.status for r in harness.recommendations.rows if r.customer_id == cust_id]
        assert statuses.count(RecommendationStatus.SUPERSEDED) == 3
        assert statuses.count(RecommendationStatus.PROPOSED) == 3

    def test_business_rule_blocks_a_candidate(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        org = harness.orgs.get(analyst_ctx.org_id)
        admin_ctx = harness.ctx_for(harness.seed_member(org, role=Role.ADMIN))  # type: ignore[arg-type]
        harness.business_rule_service.create_rule(
            admin_ctx,
            CreateRuleRequest(
                name="Block education campaigns",
                priority=1,
                conditions=[{"field": "action_code", "op": "eq", "value": "education_campaign"}],
                effect=RuleEffect.BLOCK,
            ),
        )
        cust_id = _seed_customer_with_prediction(harness, analyst_ctx.org_id)
        recs = harness.recommendation_service.generate_for_customer(analyst_ctx, cust_id)
        assert "education_campaign" not in [r.action_code for r in recs]
        assert recs[0].action_code == "free_trial"  # next-cheapest survives

        # ARCHITECTURE.md section 24: every rule block is a counted metric.
        health = harness.metrics_service.get_system_health(admin_ctx)
        by_name = {c.metric_name: c for c in health.counters}
        assert by_name["rule_block"].count == 1

    def test_generate_batch_covers_every_predicted_customer(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        _seed_customer_with_prediction(harness, analyst_ctx.org_id, ext="C1")
        _seed_customer_with_prediction(harness, analyst_ctx.org_id, ext="C2")
        run = harness.recommendation_service.generate_batch(analyst_ctx)
        assert run.customers_with_recommendations == 2
        assert run.total_recommendations == 6  # 3 each


class TestActions:
    def test_accept_and_dismiss(self, harness: Harness, analyst_ctx) -> None:  # noqa: ANN001
        cust_id = _seed_customer_with_prediction(harness, analyst_ctx.org_id)
        recs = harness.recommendation_service.generate_for_customer(analyst_ctx, cust_id)

        accepted = harness.recommendation_service.accept(analyst_ctx, recs[0].id)
        assert accepted.status is RecommendationStatus.ACCEPTED
        assert harness.audit_repo.has_action(analyst_ctx.org_id, "recommendation.accepted")

        dismissed = harness.recommendation_service.dismiss(analyst_ctx, recs[1].id, "not relevant")
        assert dismissed.status is RecommendationStatus.DISMISSED
        assert harness.audit_repo.has_action(analyst_ctx.org_id, "recommendation.dismissed")

    def test_accept_unknown_raises(self, harness: Harness, analyst_ctx) -> None:  # noqa: ANN001
        with pytest.raises(NotFoundError):
            harness.recommendation_service.accept(analyst_ctx, uuid4())

    def test_get_customer_recommendations_returns_latest_batch(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        cust_id = _seed_customer_with_prediction(harness, analyst_ctx.org_id)
        harness.recommendation_service.generate_for_customer(analyst_ctx, cust_id)
        fetched = harness.recommendation_service.get_customer_recommendations(analyst_ctx, cust_id)
        assert len(fetched) == 3


class TestGuards:
    def test_readonly_cannot_generate_or_act(self, harness: Harness) -> None:
        org = harness.seed_org()
        ro = harness.ctx_for(harness.seed_member(org, role=Role.READONLY))
        with pytest.raises(PermissionDeniedError):
            harness.recommendation_service.generate_for_customer(ro, uuid4())
        with pytest.raises(PermissionDeniedError):
            harness.recommendation_service.accept(ro, uuid4())
        assert harness.audit_repo.has_action(org.id, "permission.denied")

    def test_campaign_manager_can_generate(self, harness: Harness) -> None:
        org = harness.seed_org()
        cm_ctx = harness.ctx_for(harness.seed_member(org, role=Role.CAMPAIGN_MANAGER))
        cust_id = _seed_customer_with_prediction(harness, org.id)
        recs = harness.recommendation_service.generate_for_customer(cm_ctx, cust_id)
        assert len(recs) == 3

    def test_view_allowed_for_every_role(self, harness: Harness) -> None:
        org = harness.seed_org()
        for role in Role:
            ctx = harness.ctx_for(harness.seed_member(org, role=role))
            assert harness.recommendation_service.get_customer_recommendations(ctx, uuid4()) == []
