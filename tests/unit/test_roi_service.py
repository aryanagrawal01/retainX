"""RoiSimulatorService: cohort-driven simulation, default uplift from
effectiveness history, saved scenarios, comparison, conversion to a draft
campaign, and RBAC (FR-ROI)."""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

import pytest

from retainx.core.exceptions import NotFoundError, PermissionDeniedError
from retainx.domain.entities import ActionCatalog, ChurnPrediction
from retainx.domain.enums import ActionCategory, CampaignStatus, RiskBand, Role
from retainx.domain.read_models import CustomerUpsert
from retainx.features.campaigns.schemas import CohortFilterDTO
from retainx.features.roi.schemas import ScenarioRequest
from tests.factories import FIXED_NOW
from tests.harness import Harness


@pytest.fixture()
def harness() -> Harness:
    return Harness()


@pytest.fixture()
def admin_ctx(harness: Harness):  # noqa: ANN201
    org = harness.seed_org()
    return harness.ctx_for(harness.seed_member(org, role=Role.ADMIN))


def _seed_action(harness: Harness, org_id) -> None:  # noqa: ANN001
    harness.action_catalog.add(
        ActionCatalog(
            id=uuid4(),
            org_id=org_id,
            code="email",
            name="Retention email",
            category=ActionCategory.TOUCH,
            default_cost=Decimal("10.00"),
            default_success_prob=Decimal("0.20000"),
            parameters_schema={},
            is_active=True,
        )
    )


def _seed_customer(
    harness: Harness, org_id, ext: str, *, mrr: str, probability: str
):  # noqa: ANN001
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
        )
    )
    return customer.id


def _request(*, uplift: float | None = None) -> ScenarioRequest:
    return ScenarioRequest(
        action_code="email",
        cohort_filter=CohortFilterDTO(),
        cost_per_customer=Decimal("10"),
        fixed_cost=Decimal("0"),
        expected_uplift=uplift,
    )


class TestSimulate:
    def test_simulate_defaults_uplift_from_catalog_when_no_history(
        self, harness: Harness, admin_ctx
    ) -> None:  # noqa: ANN001
        _seed_action(harness, admin_ctx.org_id)
        _seed_customer(harness, admin_ctx.org_id, "C1", mrr="100", probability="0.5")

        result = harness.roi_simulator_service.simulate(admin_ctx, _request())

        assert result.uplift_is_default is True
        assert result.base_uplift == pytest.approx(0.20)
        assert result.cohort_size == 1
        expected = next(b for b in result.bands if b.band == "expected")
        assert expected.expected_customers_retained == pytest.approx(0.5 * 0.20)

    def test_simulate_uses_explicit_uplift_override(
        self, harness: Harness, admin_ctx
    ) -> None:  # noqa: ANN001
        _seed_action(harness, admin_ctx.org_id)
        _seed_customer(harness, admin_ctx.org_id, "C1", mrr="100", probability="0.5")

        result = harness.roi_simulator_service.simulate(admin_ctx, _request(uplift=0.5))

        assert result.uplift_is_default is False
        assert result.base_uplift == pytest.approx(0.5)

    def test_simulate_defaults_uplift_from_recorded_effectiveness(
        self, harness: Harness, admin_ctx
    ) -> None:  # noqa: ANN001
        _seed_action(harness, admin_ctx.org_id)
        _seed_customer(harness, admin_ctx.org_id, "C1", mrr="100", probability="0.5")
        action = harness.action_catalog.get_by_code(admin_ctx.org_id, "email")
        assert action is not None
        harness.action_effectiveness.record_outcome(
            admin_ctx.org_id,
            action.id,
            "value",
            None,
            "high",
            retained=True,
            prior_mean=0.2,
            now=FIXED_NOW,
        )

        result = harness.roi_simulator_service.simulate(admin_ctx, _request())

        # 1 attempt, 1 success, prior 0.2 -> above the catalog default.
        assert result.base_uplift > 0.20

    def test_unknown_action_code_raises(self, harness: Harness, admin_ctx) -> None:  # noqa: ANN001
        with pytest.raises(NotFoundError):
            harness.roi_simulator_service.simulate(admin_ctx, _request())


class TestScenariosAndConversion:
    def test_save_list_and_compare_scenarios(
        self, harness: Harness, admin_ctx
    ) -> None:  # noqa: ANN001
        _seed_action(harness, admin_ctx.org_id)
        _seed_customer(harness, admin_ctx.org_id, "C1", mrr="100", probability="0.5")
        req = _request(uplift=0.3)
        result = harness.roi_simulator_service.simulate(admin_ctx, req)

        saved = harness.roi_simulator_service.save_scenario(admin_ctx, "Scenario A", req, result)
        assert saved.name == "Scenario A"
        assert harness.audit_repo.has_action(admin_ctx.org_id, "roi_scenario.saved")

        listed = harness.roi_simulator_service.list_scenarios(admin_ctx)
        assert [s.id for s in listed] == [saved.id]

        comparison = harness.roi_simulator_service.compare(admin_ctx, [saved.id])
        assert len(comparison.scenarios) == 1
        assert comparison.scenarios[0].id == saved.id

    def test_compare_unknown_scenario_raises(
        self, harness: Harness, admin_ctx
    ) -> None:  # noqa: ANN001
        with pytest.raises(NotFoundError):
            harness.roi_simulator_service.compare(admin_ctx, [uuid4()])

    def test_to_campaign_creates_draft_with_provenance(
        self, harness: Harness, admin_ctx
    ) -> None:  # noqa: ANN001
        _seed_action(harness, admin_ctx.org_id)
        _seed_customer(harness, admin_ctx.org_id, "C1", mrr="100", probability="0.5")
        req = _request(uplift=0.3)
        result = harness.roi_simulator_service.simulate(admin_ctx, req)
        saved = harness.roi_simulator_service.save_scenario(admin_ctx, "Scenario A", req, result)

        campaign = harness.roi_simulator_service.to_campaign(admin_ctx, saved.id)

        assert campaign.status is CampaignStatus.DRAFT
        assert campaign.action_code == "email"
        assert campaign.simulation_id == saved.id
        assert campaign.cost_per_customer == pytest.approx(10.0)
        assert harness.audit_repo.has_action(admin_ctx.org_id, "roi_scenario.converted_to_campaign")

    def test_to_campaign_unknown_scenario_raises(
        self, harness: Harness, admin_ctx
    ) -> None:  # noqa: ANN001
        with pytest.raises(NotFoundError):
            harness.roi_simulator_service.to_campaign(admin_ctx, uuid4())


class TestGuards:
    def test_readonly_cannot_simulate(self, harness: Harness) -> None:
        org = harness.seed_org()
        ro = harness.ctx_for(harness.seed_member(org, role=Role.READONLY))
        _seed_action(harness, org.id)
        with pytest.raises(PermissionDeniedError):
            harness.roi_simulator_service.simulate(ro, _request())
        assert harness.audit_repo.has_action(org.id, "permission.denied")

    @pytest.mark.parametrize(
        "role", [Role.ADMIN, Role.EXECUTIVE, Role.ANALYST, Role.CAMPAIGN_MANAGER]
    )
    def test_every_non_readonly_role_can_simulate(self, harness: Harness, role: Role) -> None:
        org = harness.seed_org()
        ctx = harness.ctx_for(harness.seed_member(org, role=role))
        _seed_action(harness, org.id)
        result = harness.roi_simulator_service.simulate(ctx, _request(uplift=0.1))
        assert result.cohort_size == 0
