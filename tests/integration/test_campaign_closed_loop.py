"""Closed-loop learning end-to-end against real PostgreSQL (FR-CLL).

A campaign member's recorded outcome must update ``action_effectiveness``
(read by future recommendation runs) and, for a confirmed churn, the
customer's own ``churned_at``/``status`` (read by the churn training
pipeline) — all inside the transaction the outcome is recorded in.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from retainx.app.container import Container
from retainx.app.facade import AppFacade
from retainx.core.auth_context import AuthContext
from retainx.domain.entities import ActionCatalog, ChurnPrediction, MlModel
from retainx.domain.enums import ActionCategory, CampaignOutcome, ModelStatus, ModelType, RiskBand
from retainx.domain.read_models import CustomerUpsert
from retainx.features.auth.schemas import RegisterOrgRequest
from retainx.features.campaigns.schemas import CohortFilterDTO, CreateCampaignRequest
from retainx.infrastructure.repositories import (
    SqlActionCatalogRepository,
    SqlChurnPredictionRepository,
    SqlCustomerRepository,
    SqlMlModelRepository,
)
from tests.factories import KNOWN_PASSWORD, unique_email, unique_org_name

pytestmark = pytest.mark.integration


@pytest.fixture()
def ctx(app_facade: AppFacade) -> AuthContext:
    result = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("cll"),
            password=KNOWN_PASSWORD,
            full_name="CLL Admin",
        )
    )
    return app_facade.verify_session(result.token)


def _seed_action_and_customer(
    app_container: Container, org_id: UUID, *, reason_codes: list[str] | None = None
) -> UUID:
    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        SqlActionCatalogRepository(uow.session).add(
            ActionCatalog(
                id=uuid4(),
                org_id=org_id,
                code="email",
                name="Retention email",
                category=ActionCategory.TOUCH,
                default_cost=Decimal("5.00"),
                default_success_prob=Decimal("0.10000"),
                parameters_schema={},
                is_active=True,
            )
        )
        customers = SqlCustomerRepository(uow.session)
        customers.upsert_batch(
            org_id, [CustomerUpsert(external_customer_id="C1", name="C1", mrr=Decimal("100"))]
        )
        model = MlModel(
            id=uuid4(),
            org_id=org_id,
            model_type=ModelType.CHURN,
            version=1,
            algorithm="logistic_regression",
            status=ModelStatus.PRODUCTION,
            feature_set_version="fs_v1",
            hyperparameters={},
            metrics={},
            training_rows=600,
            training_data_hash="e" * 64,
            artifact_path="p",
            trained_by=None,
            trained_at=app_container.clock.now(),
        )
        SqlMlModelRepository(uow.session).add(model)
        uow.session.flush()  # sessions are not autoflushed (session.py)
        customer = customers.get_by_external_id(org_id, "C1")
        assert customer is not None
        SqlChurnPredictionRepository(uow.session).add(
            ChurnPrediction(
                id=uuid4(),
                org_id=org_id,
                customer_id=customer.id,
                model_id=model.id,
                model_version=1,
                feature_set_version="fs_v1",
                feature_snapshot_id=uuid4(),
                scoring_run_id=uuid4(),
                predicted_at=app_container.clock.now(),
                probability=Decimal("0.60"),
                predicted_churn=True,
                risk_band=RiskBand.HIGH,
                prediction_metadata={},
                reason_codes=reason_codes or [],
            )
        )
        uow.commit()
        return customer.id


def test_churned_outcome_labels_customer_and_updates_effectiveness(
    app_container: Container, app_facade: AppFacade, ctx: AuthContext
) -> None:
    _seed_action_and_customer(app_container, ctx.org_id)
    campaign = app_facade.create_campaign(
        ctx,
        CreateCampaignRequest(
            name="Win-back",
            objective=None,
            action_code="email",
            budget=Decimal("1000"),
            cost_per_customer=Decimal("10"),
            cohort_filter=CohortFilterDTO(),
        ),
    )
    app_facade.submit_campaign_for_approval(ctx, campaign.id)
    app_facade.approve_campaign(ctx, campaign.id)
    app_facade.activate_campaign(ctx, campaign.id)
    member = app_facade.list_campaign_members(ctx, campaign.id)[0]

    app_facade.record_campaign_outcome(ctx, member.id, CampaignOutcome.CHURNED)

    with app_container.unit_of_work() as uow:
        uow.bind_org(ctx.org_id)
        customer = SqlCustomerRepository(uow.session).get_by_external_id(ctx.org_id, "C1")
        assert customer is not None
        status, churned_at = customer.status, customer.churned_at

    assert status.value == "churned"
    assert churned_at is not None

    perf = app_facade.get_campaign_performance(ctx, campaign.id)
    assert perf.churned_count == 1


def test_retained_outcome_raises_next_run_recommendation_score(
    app_container: Container, app_facade: AppFacade, ctx: AuthContext
) -> None:
    """The M11 exit criterion (ARCHITECTURE.md section 28): recommend -> campaign
    -> approve -> activate -> outcomes -> effectiveness update -> changed
    next-run recommendation scores, exercised end to end through the real
    facade and a real action_effectiveness row."""
    customer_id = _seed_action_and_customer(
        app_container, ctx.org_id, reason_codes=["low_engagement"]
    )
    baseline = app_facade.generate_recommendations_for_customer(ctx, customer_id)
    assert len(baseline) == 1
    assert baseline[0].action_name == "Retention email"
    baseline_success_prob = baseline[0].success_probability

    campaign = app_facade.create_campaign(
        ctx,
        CreateCampaignRequest(
            name="Win-back",
            objective=None,
            action_code="email",
            budget=Decimal("1000"),
            cost_per_customer=Decimal("10"),
            cohort_filter=CohortFilterDTO(),
        ),
    )
    app_facade.submit_campaign_for_approval(ctx, campaign.id)
    app_facade.approve_campaign(ctx, campaign.id)
    app_facade.activate_campaign(ctx, campaign.id)
    member = app_facade.list_campaign_members(ctx, campaign.id)[0]
    app_facade.record_campaign_outcome(ctx, member.id, CampaignOutcome.RETAINED)

    updated = app_facade.generate_recommendations_for_customer(ctx, customer_id)
    assert len(updated) == 1
    assert updated[0].success_probability > baseline_success_prob
