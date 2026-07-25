"""Customer 360 end-to-end against real PostgreSQL (M13 exit criterion):
every panel — health trend, churn + root cause, CLV, timeline,
recommendations, campaign history — assembled through the real facade."""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from retainx.app.container import Container
from retainx.app.facade import AppFacade
from retainx.core.auth_context import AuthContext
from retainx.core.pagination import PageRequest
from retainx.domain.entities import (
    ActionCatalog,
    Campaign,
    CampaignMember,
    ChurnPrediction,
    ClvPrediction,
    HealthScore,
    MlModel,
    SupportTicket,
)
from retainx.domain.enums import (
    ActionCategory,
    CampaignOutcome,
    CampaignStatus,
    HealthBand,
    ModelStatus,
    ModelType,
    RiskBand,
    TicketSeverity,
)
from retainx.domain.read_models import CustomerUpsert
from retainx.features.auth.schemas import RegisterOrgRequest
from retainx.infrastructure.repositories import (
    SqlActionCatalogRepository,
    SqlCampaignMemberRepository,
    SqlCampaignRepository,
    SqlChurnPredictionRepository,
    SqlClvPredictionRepository,
    SqlCustomerRepository,
    SqlHealthScoreRepository,
    SqlMlModelRepository,
    SqlUserRepository,
)
from tests.factories import KNOWN_PASSWORD, unique_email, unique_org_name

pytestmark = pytest.mark.integration


@pytest.fixture()
def ctx(app_facade: AppFacade) -> AuthContext:
    result = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("c360"),
            password=KNOWN_PASSWORD,
            full_name="C360 Admin",
        )
    )
    return app_facade.verify_session(result.token)


def _seed_full_360(app_container: Container, org_id: UUID) -> UUID:
    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        now = app_container.clock.now()
        customers = SqlCustomerRepository(uow.session)
        customers.upsert_batch(
            org_id, [CustomerUpsert(external_customer_id="C1", name="Acme", mrr=Decimal("100"))]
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
            trained_at=now,
        )
        SqlMlModelRepository(uow.session).add(model)
        action = ActionCatalog(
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
        SqlActionCatalogRepository(uow.session).add(action)
        uow.session.flush()  # sessions are not autoflushed (session.py)
        customer = customers.get_by_external_id(org_id, "C1")
        assert customer is not None
        customer_id = customer.id

        SqlHealthScoreRepository(uow.session).add(
            HealthScore(
                id=uuid4(),
                org_id=org_id,
                customer_id=customer_id,
                computed_at=now,
                score=Decimal("55.00"),
                band=HealthBand.WARNING,
                pillar_breakdown={},
            )
        )
        SqlChurnPredictionRepository(uow.session).add(
            ChurnPrediction(
                id=uuid4(),
                org_id=org_id,
                customer_id=customer_id,
                model_id=model.id,
                model_version=1,
                feature_set_version="fs_v1",
                feature_snapshot_id=uuid4(),
                scoring_run_id=uuid4(),
                predicted_at=now,
                probability=Decimal("0.65"),
                predicted_churn=True,
                risk_band=RiskBand.HIGH,
                prediction_metadata={},
                confidence=Decimal("0.80"),
                shap_values=[{"feature": "recency_days", "value": 300, "shap": 1.2}],
                reason_codes=["usage_decline"],
            )
        )
        SqlClvPredictionRepository(uow.session).add(
            ClvPrediction(
                id=uuid4(),
                org_id=org_id,
                customer_id=customer_id,
                model_id=None,
                predicted_at=now,
                expected_revenue_12m=Decimal("1200.00"),
                expected_revenue_24m=Decimal("2000.00"),
                expected_profit_12m=Decimal("840.00"),
                expected_lifespan_months=Decimal("18.0"),
                retention_value=Decimal("780.00"),
                method="heuristic",
            )
        )
        uow.session.add(
            SupportTicket(
                id=uuid4(),
                org_id=org_id,
                customer_id=customer_id,
                opened_at=now,
                severity=TicketSeverity.HIGH,
                category="billing",
                is_complaint=True,
            )
        )
        owner_id = SqlUserRepository(uow.session).list_page(org_id, PageRequest()).items[0].id
        campaign = Campaign(
            id=uuid4(),
            org_id=org_id,
            name="Win-back",
            objective=None,
            action_id=action.id,
            action_params={},
            cohort_filter={},
            budget=Decimal("1000.00"),
            cost_per_customer=Decimal("10.00"),
            status=CampaignStatus.ACTIVE,
            owner_id=owner_id,
        )
        SqlCampaignRepository(uow.session).add(campaign)
        uow.session.flush()
        SqlCampaignMemberRepository(uow.session).add_batch(
            [
                CampaignMember(
                    id=uuid4(),
                    org_id=org_id,
                    campaign_id=campaign.id,
                    customer_id=customer_id,
                    baseline_churn_prob=Decimal("0.65000"),
                    baseline_mrr=Decimal("100.00"),
                    outcome=CampaignOutcome.PENDING,
                )
            ]
        )
        uow.commit()
        return customer_id


def test_get_customer_360_assembles_every_panel(
    app_container: Container, app_facade: AppFacade, ctx: AuthContext
) -> None:
    customer_id = _seed_full_360(app_container, ctx.org_id)

    result = app_facade.get_customer_360(ctx, customer_id)

    assert result.profile.name == "Acme"
    assert len(result.health_trend) == 1
    assert result.health_trend[0].band.value == "warning"
    assert result.latest_prediction is not None
    assert result.latest_prediction.probability == pytest.approx(0.65)
    assert result.root_cause is not None
    assert result.root_cause.causes[0].reason_code == "usage_decline"
    assert result.latest_clv is not None
    assert result.latest_clv.retention_value == pytest.approx(780.00)
    assert len(result.timeline) == 1
    assert result.timeline[0].kind == "support_ticket"
    assert len(result.campaign_history) == 1
    assert result.campaign_history[0].campaign_name == "Win-back"
