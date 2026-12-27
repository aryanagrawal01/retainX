"""CampaignService: lifecycle, cohort activation, closed-loop outcomes, RBAC
(FR-CAM, FR-CLL)."""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

import pytest

from retainx.core.exceptions import (
    InvalidStateTransitionError,
    NotFoundError,
    PermissionDeniedError,
)
from retainx.core.pagination import PageRequest
from retainx.domain.entities import ActionCatalog, ChurnPrediction
from retainx.domain.enums import ActionCategory, CampaignOutcome, CampaignStatus, RiskBand, Role
from retainx.domain.read_models import CustomerUpsert
from retainx.features.campaigns.schemas import CohortFilterDTO, CreateCampaignRequest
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


def _seed_customer_with_prediction(
    harness: Harness, org_id, ext: str, *, probability: str = "0.60"  # noqa: ANN001
):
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
            probability=Decimal(probability),
            predicted_churn=True,
            risk_band=RiskBand.HIGH,
            prediction_metadata={},
        )
    )
    return customer.id


def _create_request() -> CreateCampaignRequest:
    return CreateCampaignRequest(
        name="Win-back Q3",
        objective="Reduce churn among at-risk accounts",
        action_code="email",
        budget=Decimal("1000"),
        cost_per_customer=Decimal("10"),
        cohort_filter=CohortFilterDTO(),
    )


class TestLifecycle:
    def test_create_starts_in_draft(self, harness: Harness, admin_ctx) -> None:  # noqa: ANN001
        _seed_action(harness, admin_ctx.org_id)
        campaign = harness.campaign_service.create_campaign(admin_ctx, _create_request())
        assert campaign.status is CampaignStatus.DRAFT
        assert campaign.action_code == "email"
        assert harness.audit_repo.has_action(admin_ctx.org_id, "campaign.created")

    def test_create_unknown_action_raises(
        self, harness: Harness, admin_ctx
    ) -> None:  # noqa: ANN001
        with pytest.raises(NotFoundError):
            harness.campaign_service.create_campaign(
                admin_ctx, _create_request().model_copy(update={"action_code": "nope"})
            )

    def test_full_approval_flow(self, harness: Harness, admin_ctx) -> None:  # noqa: ANN001
        _seed_action(harness, admin_ctx.org_id)
        campaign = harness.campaign_service.create_campaign(admin_ctx, _create_request())
        submitted = harness.campaign_service.submit_for_approval(admin_ctx, campaign.id)
        assert submitted.status is CampaignStatus.PENDING_APPROVAL

        approved = harness.campaign_service.approve(admin_ctx, campaign.id, "looks good")
        assert approved.status is CampaignStatus.APPROVED
        assert approved.approval_note == "looks good"
        assert harness.audit_repo.has_action(admin_ctx.org_id, "campaign.approved")

    def test_submit_for_approval_notifies_admins_and_executives(
        self, harness: Harness, admin_ctx
    ) -> None:  # noqa: ANN001
        """FR-NOT-01: a submitted campaign notifies every approver (Admin/
        Executive), not the Campaign Manager who submitted it."""
        org = harness.orgs.get(admin_ctx.org_id)
        executive = harness.seed_member(org, role=Role.EXECUTIVE)
        campaign_manager = harness.seed_member(org, role=Role.CAMPAIGN_MANAGER)
        _seed_action(harness, admin_ctx.org_id)
        campaign = harness.campaign_service.create_campaign(admin_ctx, _create_request())

        harness.campaign_service.submit_for_approval(admin_ctx, campaign.id)

        exec_ctx = harness.ctx_for(executive)
        cm_ctx = harness.ctx_for(campaign_manager)
        assert harness.notification_service.unread_count(admin_ctx) == 1
        assert harness.notification_service.unread_count(exec_ctx) == 1
        assert harness.notification_service.unread_count(cm_ctx) == 0

    def test_reject_then_resubmit(self, harness: Harness, admin_ctx) -> None:  # noqa: ANN001
        _seed_action(harness, admin_ctx.org_id)
        campaign = harness.campaign_service.create_campaign(admin_ctx, _create_request())
        harness.campaign_service.submit_for_approval(admin_ctx, campaign.id)
        rejected = harness.campaign_service.reject(admin_ctx, campaign.id, "not now")
        assert rejected.status is CampaignStatus.REJECTED

        resubmitted = harness.campaign_service.submit_for_approval(admin_ctx, campaign.id)
        assert resubmitted.status is CampaignStatus.PENDING_APPROVAL

    def test_illegal_transition_raises(self, harness: Harness, admin_ctx) -> None:  # noqa: ANN001
        _seed_action(harness, admin_ctx.org_id)
        campaign = harness.campaign_service.create_campaign(admin_ctx, _create_request())
        with pytest.raises(InvalidStateTransitionError):
            harness.campaign_service.activate(admin_ctx, campaign.id)  # draft -> active illegal

    def test_activate_freezes_baselines_and_enrolls_cohort(
        self, harness: Harness, admin_ctx
    ) -> None:  # noqa: ANN001
        _seed_action(harness, admin_ctx.org_id)
        cust_id = _seed_customer_with_prediction(
            harness, admin_ctx.org_id, "C1", probability="0.42"
        )
        campaign = harness.campaign_service.create_campaign(admin_ctx, _create_request())
        harness.campaign_service.submit_for_approval(admin_ctx, campaign.id)
        harness.campaign_service.approve(admin_ctx, campaign.id)
        activated = harness.campaign_service.activate(admin_ctx, campaign.id)

        assert activated.status is CampaignStatus.ACTIVE
        assert activated.member_count == 1
        members = harness.campaign_service.list_members(admin_ctx, campaign.id)
        assert len(members) == 1
        assert members[0].customer_id == cust_id
        assert members[0].baseline_churn_prob == pytest.approx(0.42)
        assert members[0].baseline_mrr == pytest.approx(100.0)
        assert members[0].outcome is CampaignOutcome.PENDING


class TestClosedLoop:
    def test_record_outcome_updates_action_effectiveness(
        self, harness: Harness, admin_ctx
    ) -> None:  # noqa: ANN001
        _seed_action(harness, admin_ctx.org_id)
        _seed_customer_with_prediction(harness, admin_ctx.org_id, "C1", probability="0.50")
        campaign = harness.campaign_service.create_campaign(admin_ctx, _create_request())
        harness.campaign_service.submit_for_approval(admin_ctx, campaign.id)
        harness.campaign_service.approve(admin_ctx, campaign.id)
        harness.campaign_service.activate(admin_ctx, campaign.id)
        member = harness.campaign_service.list_members(admin_ctx, campaign.id)[0]

        contacted = harness.campaign_service.record_contact(admin_ctx, member.id)
        assert contacted.contacted_at is not None

        # No effectiveness row exists yet before any outcome.
        action = harness.action_catalog.get_by_code(admin_ctx.org_id, "email")
        assert action is not None
        assert (
            harness.action_effectiveness.get(admin_ctx.org_id, action.id, "value", None, "high")
            is None
        )

        outcome_dto = harness.campaign_service.record_outcome(
            admin_ctx, member.id, CampaignOutcome.RETAINED
        )
        assert outcome_dto.outcome is CampaignOutcome.RETAINED
        assert harness.audit_repo.has_action(admin_ctx.org_id, "campaign_member.outcome_recorded")

        row = harness.action_effectiveness.get(admin_ctx.org_id, action.id, "value", None, "high")
        assert row is not None
        assert row.attempts == 1
        assert row.successes == 1
        # Bayesian rate with 1 success/1 attempt, prior 0.2 -> above the prior.
        assert row.success_rate is not None
        assert float(row.success_rate) > 0.2

    def test_churned_outcome_does_not_count_as_success(
        self, harness: Harness, admin_ctx
    ) -> None:  # noqa: ANN001
        _seed_action(harness, admin_ctx.org_id)
        _seed_customer_with_prediction(harness, admin_ctx.org_id, "C1")
        campaign = harness.campaign_service.create_campaign(admin_ctx, _create_request())
        harness.campaign_service.submit_for_approval(admin_ctx, campaign.id)
        harness.campaign_service.approve(admin_ctx, campaign.id)
        harness.campaign_service.activate(admin_ctx, campaign.id)
        member = harness.campaign_service.list_members(admin_ctx, campaign.id)[0]

        harness.campaign_service.record_outcome(admin_ctx, member.id, CampaignOutcome.CHURNED)
        action = harness.action_catalog.get_by_code(admin_ctx.org_id, "email")
        assert action is not None
        row = harness.action_effectiveness.get(admin_ctx.org_id, action.id, "value", None, "high")
        assert row is not None
        assert row.attempts == 1
        assert row.successes == 0

    def test_churned_outcome_becomes_a_training_label(
        self, harness: Harness, admin_ctx
    ) -> None:  # noqa: ANN001
        """FR-CLL-04: a confirmed churn outcome labels the customer for the
        next churn-model retraining run, via the same churned_at/status field
        the import pipeline already populates."""
        _seed_action(harness, admin_ctx.org_id)
        cust_id = _seed_customer_with_prediction(harness, admin_ctx.org_id, "C1")
        campaign = harness.campaign_service.create_campaign(admin_ctx, _create_request())
        harness.campaign_service.submit_for_approval(admin_ctx, campaign.id)
        harness.campaign_service.approve(admin_ctx, campaign.id)
        harness.campaign_service.activate(admin_ctx, campaign.id)
        member = harness.campaign_service.list_members(admin_ctx, campaign.id)[0]

        harness.campaign_service.record_outcome(admin_ctx, member.id, CampaignOutcome.CHURNED)

        customer = harness.customers.get(admin_ctx.org_id, cust_id)
        assert customer is not None
        assert customer.status.value == "churned"
        assert customer.churned_at == harness.clock.now().date()

    def test_retained_outcome_does_not_set_churned_at(
        self, harness: Harness, admin_ctx
    ) -> None:  # noqa: ANN001
        _seed_action(harness, admin_ctx.org_id)
        cust_id = _seed_customer_with_prediction(harness, admin_ctx.org_id, "C1")
        campaign = harness.campaign_service.create_campaign(admin_ctx, _create_request())
        harness.campaign_service.submit_for_approval(admin_ctx, campaign.id)
        harness.campaign_service.approve(admin_ctx, campaign.id)
        harness.campaign_service.activate(admin_ctx, campaign.id)
        member = harness.campaign_service.list_members(admin_ctx, campaign.id)[0]

        harness.campaign_service.record_outcome(admin_ctx, member.id, CampaignOutcome.RETAINED)

        customer = harness.customers.get(admin_ctx.org_id, cust_id)
        assert customer is not None
        assert customer.churned_at is None

    def test_get_performance_reflects_recorded_outcomes(
        self, harness: Harness, admin_ctx
    ) -> None:  # noqa: ANN001
        _seed_action(harness, admin_ctx.org_id)
        _seed_customer_with_prediction(harness, admin_ctx.org_id, "C1", probability="0.5")
        campaign = harness.campaign_service.create_campaign(admin_ctx, _create_request())
        harness.campaign_service.submit_for_approval(admin_ctx, campaign.id)
        harness.campaign_service.approve(admin_ctx, campaign.id)
        harness.campaign_service.activate(admin_ctx, campaign.id)
        member = harness.campaign_service.list_members(admin_ctx, campaign.id)[0]
        harness.campaign_service.record_contact(admin_ctx, member.id)
        harness.campaign_service.record_outcome(admin_ctx, member.id, CampaignOutcome.RETAINED)

        perf = harness.campaign_service.get_performance(admin_ctx, campaign.id)
        assert perf.retained_count == 1
        assert perf.realized_revenue_saved == pytest.approx(100.0)
        assert perf.realized_cost == pytest.approx(10.0)


class TestGuards:
    def test_readonly_cannot_manage(self, harness: Harness) -> None:
        org = harness.seed_org()
        ro = harness.ctx_for(harness.seed_member(org, role=Role.READONLY))
        with pytest.raises(PermissionDeniedError):
            harness.campaign_service.create_campaign(ro, _create_request())
        assert harness.audit_repo.has_action(org.id, "permission.denied")

    def test_only_admin_or_executive_can_approve(self, harness: Harness) -> None:
        org = harness.seed_org()
        admin = harness.ctx_for(harness.seed_member(org, role=Role.ADMIN))
        cm = harness.ctx_for(harness.seed_member(org, role=Role.CAMPAIGN_MANAGER))
        _seed_action(harness, org.id)
        campaign = harness.campaign_service.create_campaign(admin, _create_request())
        harness.campaign_service.submit_for_approval(admin, campaign.id)
        # Campaign Manager can create/submit but not approve.
        with pytest.raises(PermissionDeniedError):
            harness.campaign_service.approve(cm, campaign.id)
        # Admin can approve.
        harness.campaign_service.approve(admin, campaign.id)

    def test_view_allowed_for_every_role(self, harness: Harness) -> None:
        org = harness.seed_org()
        for role in Role:
            ctx = harness.ctx_for(harness.seed_member(org, role=role))
            page = harness.campaign_service.list_campaigns(ctx, PageRequest())
            assert page.total == 0
