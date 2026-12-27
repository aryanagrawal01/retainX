"""ROI simulator end-to-end against real PostgreSQL (M12 exit criterion):
simulate -> save -> compare -> convert to a draft campaign carrying full
provenance (FR-ROI-03)."""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

import pytest

from retainx.app.container import Container
from retainx.app.facade import AppFacade
from retainx.core.auth_context import AuthContext
from retainx.core.pagination import PageRequest
from retainx.domain.entities import ActionCatalog, ChurnPrediction, MlModel
from retainx.domain.enums import ActionCategory, CampaignStatus, ModelStatus, ModelType, RiskBand
from retainx.domain.read_models import CustomerUpsert
from retainx.features.auth.schemas import RegisterOrgRequest
from retainx.features.campaigns.schemas import CohortFilterDTO
from retainx.features.roi.schemas import ScenarioRequest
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
            email=unique_email("roiflow"),
            password=KNOWN_PASSWORD,
            full_name="ROI Admin",
        )
    )
    return app_facade.verify_session(result.token)


def _seed_action_and_customers(app_container: Container, org_id) -> None:  # noqa: ANN001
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
            org_id,
            [
                CustomerUpsert(external_customer_id="C1", name="C1", mrr=Decimal("100")),
                CustomerUpsert(external_customer_id="C2", name="C2", mrr=Decimal("200")),
            ],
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
        churn_repo = SqlChurnPredictionRepository(uow.session)
        for ext, probability in (("C1", "0.5"), ("C2", "0.25")):
            customer = customers.get_by_external_id(org_id, ext)
            assert customer is not None
            churn_repo.add(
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
                    probability=Decimal(probability),
                    predicted_churn=True,
                    risk_band=RiskBand.HIGH,
                    prediction_metadata={},
                )
            )
        uow.commit()


def test_simulate_save_compare_and_convert_to_campaign(
    app_container: Container, app_facade: AppFacade, ctx: AuthContext
) -> None:
    _seed_action_and_customers(app_container, ctx.org_id)

    req = ScenarioRequest(
        action_code="email",
        cohort_filter=CohortFilterDTO(),
        cost_per_customer=Decimal("10"),
        fixed_cost=Decimal("50"),
        expected_uplift=0.2,
    )
    result = app_facade.simulate_roi(ctx, req)
    assert result.cohort_size == 2
    # campaign_cost = 50 + 10*2 = 70
    assert result.campaign_cost == pytest.approx(70.0)

    saved = app_facade.save_roi_scenario(ctx, "Win-back scenario", req, result)
    assert saved.name == "Win-back scenario"

    listed = app_facade.list_roi_scenarios(ctx)
    assert [s.id for s in listed] == [saved.id]

    comparison = app_facade.compare_roi_scenarios(ctx, [saved.id])
    assert len(comparison.scenarios) == 1

    campaign = app_facade.convert_scenario_to_campaign(ctx, saved.id)
    assert campaign.status is CampaignStatus.DRAFT
    assert campaign.simulation_id == saved.id
    assert campaign.action_code == "email"

    # Provenance survives a round trip through the campaign list too.
    page = app_facade.list_campaigns(ctx, PageRequest())
    assert any(c.id == campaign.id and c.simulation_id == saved.id for c in page.items)
