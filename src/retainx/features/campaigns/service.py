"""CampaignService: lifecycle, member enrollment, and closed-loop outcome
tracking (FR-CAM, FR-CLL).

``activate`` is where a campaign's cohort is resolved and member baselines
are frozen (FR-CAM-04); ``record_outcome`` is where the closed loop fires —
a retained/churned outcome updates ``action_effectiveness`` (section 16.2),
so the next recommendation run reflects what actually happened, and (FR-CLL-04)
a churned outcome writes ``customers.churned_at``/``status`` — the same field
the training pipeline (``churn/training.py``) already reads — so it becomes a
label the next retraining run picks up with no separate outcomes-to-labels
table (see ``_apply_outcome_label``).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from retainx.core.auth_context import AuthContext
from retainx.core.authz import AccessGuard, Permission
from retainx.core.exceptions import NotFoundError
from retainx.core.pagination import Page, PageRequest
from retainx.core.time import Clock
from retainx.domain.entities import ActionCatalog, Campaign, CampaignMember, Customer
from retainx.domain.enums import (
    CampaignOutcome,
    CampaignStatus,
    CustomerStatus,
    NotificationType,
    Role,
    SegmentScheme,
)
from retainx.domain.interfaces.repositories import (
    ActionCatalogRepository,
    ActionEffectivenessRepository,
    CampaignMemberRepository,
    CampaignRepository,
    ChurnPredictionRepository,
    CustomerRepository,
    SegmentMembershipRepository,
    UserRepository,
)
from retainx.domain.interfaces.uow import UnitOfWorkFactory
from retainx.domain.read_models import CustomerFilter
from retainx.features.audit.actions import AuditAction
from retainx.features.audit.service import AuditWriter
from retainx.features.campaigns.lifecycle import CAMPAIGN_MACHINE
from retainx.features.campaigns.performance import compute_performance
from retainx.features.campaigns.schemas import (
    CampaignDTO,
    CampaignMemberDTO,
    CampaignPerformanceDTO,
    CreateCampaignRequest,
)
from retainx.features.churn.scoring import risk_band
from retainx.features.customers.cohort import resolve_cohort
from retainx.features.notifications.service import (
    NotificationRepoFactory,
    NotificationWriter,
    recipients_with_roles,
)
from retainx.features.segmentation.lookup import customer_value_tier

CampaignRepoFactory = Callable[[Session], CampaignRepository]
MemberRepoFactory = Callable[[Session], CampaignMemberRepository]
CustomerRepoFactory = Callable[[Session], CustomerRepository]

ChurnPredictionRepoFactory = Callable[[Session], ChurnPredictionRepository]
CatalogRepoFactory = Callable[[Session], ActionCatalogRepository]
EffectivenessRepoFactory = Callable[[Session], ActionEffectivenessRepository]
MembershipRepoFactory = Callable[[Session], SegmentMembershipRepository]
UserRepoFactory = Callable[[Session], UserRepository]

_APPROVER_ROLES = (Role.ADMIN, Role.EXECUTIVE)


class CampaignService:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        campaigns: CampaignRepoFactory,
        members: MemberRepoFactory,
        customers: CustomerRepoFactory,
        churn_predictions: ChurnPredictionRepoFactory,
        catalog: CatalogRepoFactory,
        effectiveness: EffectivenessRepoFactory,
        memberships: MembershipRepoFactory,
        users: UserRepoFactory,
        notifications: NotificationRepoFactory,
        notifier: NotificationWriter,
        audit: AuditWriter,
        guard: AccessGuard,
        clock: Clock,
    ) -> None:
        self._uow_factory = uow_factory
        self._campaigns = campaigns
        self._members = members
        self._customers = customers
        self._churn_predictions = churn_predictions
        self._catalog = catalog
        self._effectiveness = effectiveness
        self._memberships = memberships
        self._users = users
        self._notifications = notifications
        self._notifier = notifier
        self._audit = audit
        self._guard = guard
        self._clock = clock

    # --- Lifecycle ---------------------------------------------------------

    def create_campaign(self, ctx: AuthContext, req: CreateCampaignRequest) -> CampaignDTO:
        self._guard.require(ctx, Permission.CAMPAIGN_MANAGE)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            action = self._catalog(uow.session).get_by_code(ctx.org_id, req.action_code)
            if action is None:
                raise NotFoundError("ActionCatalog", req.action_code)
            campaign = build_campaign(
                org_id=ctx.org_id, owner_id=ctx.user_id, action_id=action.id, req=req
            )
            self._campaigns(uow.session).add(campaign)
            self._audit.record_in(
                uow.session,
                org_id=ctx.org_id,
                actor_id=ctx.user_id,
                action=AuditAction.CAMPAIGN_CREATED,
                entity_type="campaign",
                entity_id=campaign.id,
                detail={"name": campaign.name, "action_code": req.action_code},
            )
            uow.commit()
            return campaign_to_dto(campaign, action, member_count=0)

    def submit_for_approval(self, ctx: AuthContext, campaign_id: UUID) -> CampaignDTO:
        return self._transition(
            ctx,
            campaign_id,
            CampaignStatus.PENDING_APPROVAL,
            Permission.CAMPAIGN_MANAGE,
            AuditAction.CAMPAIGN_SUBMITTED,
        )

    def approve(self, ctx: AuthContext, campaign_id: UUID, note: str | None = None) -> CampaignDTO:
        return self._transition(
            ctx,
            campaign_id,
            CampaignStatus.APPROVED,
            Permission.CAMPAIGN_APPROVE,
            AuditAction.CAMPAIGN_APPROVED,
            approver_id=ctx.user_id,
            approval_note=note,
        )

    def reject(self, ctx: AuthContext, campaign_id: UUID, note: str | None = None) -> CampaignDTO:
        return self._transition(
            ctx,
            campaign_id,
            CampaignStatus.REJECTED,
            Permission.CAMPAIGN_APPROVE,
            AuditAction.CAMPAIGN_REJECTED,
            approver_id=ctx.user_id,
            approval_note=note,
        )

    def cancel(self, ctx: AuthContext, campaign_id: UUID) -> CampaignDTO:
        return self._transition(
            ctx,
            campaign_id,
            CampaignStatus.CANCELLED,
            Permission.CAMPAIGN_MANAGE,
            AuditAction.CAMPAIGN_CANCELLED,
        )

    def activate(self, ctx: AuthContext, campaign_id: UUID) -> CampaignDTO:
        self._guard.require(ctx, Permission.CAMPAIGN_MANAGE)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            campaigns_repo = self._campaigns(uow.session)
            campaign = campaigns_repo.get(ctx.org_id, campaign_id)
            if campaign is None:
                raise NotFoundError("Campaign", str(campaign_id))
            CAMPAIGN_MACHINE.validate(campaign.status, CampaignStatus.ACTIVE)

            cohort_filter = CustomerFilter(
                query=campaign.cohort_filter.get("query"),
                status=campaign.cohort_filter.get("status"),
                region=campaign.cohort_filter.get("region"),
                product=campaign.cohort_filter.get("product"),
            )
            customers_repo = self._customers(uow.session)
            churn_repo = self._churn_predictions(uow.session)
            cohort = resolve_cohort(customers_repo, ctx.org_id, cohort_filter)

            now = self._clock.now()
            enrolled: list[CampaignMember] = []
            for customer in cohort:
                latest = churn_repo.latest_for_customer(ctx.org_id, customer.id)
                baseline_prob = latest.probability if latest is not None else Decimal("0")
                enrolled.append(
                    CampaignMember(
                        id=uuid4(),
                        org_id=ctx.org_id,
                        campaign_id=campaign.id,
                        customer_id=customer.id,
                        baseline_churn_prob=baseline_prob,
                        baseline_mrr=customer.mrr,
                        outcome=CampaignOutcome.PENDING,
                    )
                )
            self._members(uow.session).add_batch(enrolled)
            campaign.status = CampaignStatus.ACTIVE
            if campaign.starts_at is None:
                campaign.starts_at = now.date()

            self._audit.record_in(
                uow.session,
                org_id=ctx.org_id,
                actor_id=ctx.user_id,
                action=AuditAction.CAMPAIGN_ACTIVATED,
                entity_type="campaign",
                entity_id=campaign.id,
                detail={"member_count": len(enrolled)},
            )
            action = self._catalog(uow.session).get(ctx.org_id, campaign.action_id)
            assert action is not None
            dto = campaign_to_dto(campaign, action, member_count=len(enrolled))
            uow.commit()
            return dto

    # --- Member tracking -----------------------------------------------------

    def record_contact(self, ctx: AuthContext, member_id: UUID) -> CampaignMemberDTO:
        self._guard.require(ctx, Permission.CAMPAIGN_MANAGE)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            member, customer = self._get_member_and_customer(uow.session, ctx.org_id, member_id)
            member.contacted_at = self._clock.now()
            self._audit.record_in(
                uow.session,
                org_id=ctx.org_id,
                actor_id=ctx.user_id,
                action=AuditAction.CAMPAIGN_MEMBER_CONTACTED,
                entity_type="campaign_member",
                entity_id=member.id,
            )
            dto = _member_dto(member, customer)
            uow.commit()
            return dto

    def record_action_delivered(self, ctx: AuthContext, member_id: UUID) -> CampaignMemberDTO:
        self._guard.require(ctx, Permission.CAMPAIGN_MANAGE)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            member, customer = self._get_member_and_customer(uow.session, ctx.org_id, member_id)
            member.action_delivered_at = self._clock.now()
            dto = _member_dto(member, customer)
            uow.commit()
            return dto

    def record_outcome(
        self, ctx: AuthContext, member_id: UUID, outcome: CampaignOutcome
    ) -> CampaignMemberDTO:
        self._guard.require(ctx, Permission.CAMPAIGN_MANAGE)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            member, customer = self._get_member_and_customer(uow.session, ctx.org_id, member_id)
            campaign = self._campaigns(uow.session).get(ctx.org_id, member.campaign_id)
            assert campaign is not None
            now = self._clock.now()
            member.outcome = outcome
            member.outcome_recorded_at = now
            if outcome in (CampaignOutcome.RETAINED, CampaignOutcome.CHURNED):
                self._update_effectiveness(uow.session, ctx.org_id, campaign, member, outcome, now)
                _apply_outcome_label(customer, outcome, now)
            self._audit.record_in(
                uow.session,
                org_id=ctx.org_id,
                actor_id=ctx.user_id,
                action=AuditAction.CAMPAIGN_MEMBER_OUTCOME_RECORDED,
                entity_type="campaign_member",
                entity_id=member.id,
                detail={"outcome": outcome.value},
            )
            dto = _member_dto(member, customer)
            uow.commit()
            return dto

    def record_outcomes_bulk(
        self, ctx: AuthContext, campaign_id: UUID, outcomes: Mapping[UUID, CampaignOutcome]
    ) -> int:
        """Record many outcomes in one transaction (a lighter-weight
        alternative to a full CSV bulk-import pipeline; see ADR-0012)."""
        self._guard.require(ctx, Permission.CAMPAIGN_MANAGE)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            campaign = self._campaigns(uow.session).get(ctx.org_id, campaign_id)
            if campaign is None:
                raise NotFoundError("Campaign", str(campaign_id))
            members_repo = self._members(uow.session)
            now = self._clock.now()
            updated = 0
            for member_id, outcome in outcomes.items():
                member = members_repo.get(ctx.org_id, member_id)
                if member is None or member.campaign_id != campaign_id:
                    continue
                member.outcome = outcome
                member.outcome_recorded_at = now
                if outcome in (CampaignOutcome.RETAINED, CampaignOutcome.CHURNED):
                    self._update_effectiveness(
                        uow.session, ctx.org_id, campaign, member, outcome, now
                    )
                    customer = self._customers(uow.session).get(ctx.org_id, member.customer_id)
                    if customer is not None:
                        _apply_outcome_label(customer, outcome, now)
                updated += 1
            self._audit.record_in(
                uow.session,
                org_id=ctx.org_id,
                actor_id=ctx.user_id,
                action=AuditAction.CAMPAIGN_MEMBER_OUTCOME_RECORDED,
                entity_type="campaign",
                entity_id=campaign_id,
                detail={"count": updated},
            )
            uow.commit()
            return updated

    # --- Reads ---------------------------------------------------------------

    def get_campaign(self, ctx: AuthContext, campaign_id: UUID) -> CampaignDTO:
        self._guard.require(ctx, Permission.CAMPAIGN_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            campaign = self._campaigns(uow.session).get(ctx.org_id, campaign_id)
            if campaign is None:
                raise NotFoundError("Campaign", str(campaign_id))
            action = self._catalog(uow.session).get(ctx.org_id, campaign.action_id)
            assert action is not None
            member_count = len(
                self._members(uow.session).list_for_campaign(ctx.org_id, campaign_id)
            )
            return campaign_to_dto(campaign, action, member_count=member_count)

    def list_campaigns(
        self, ctx: AuthContext, page: PageRequest, status: CampaignStatus | None = None
    ) -> Page[CampaignDTO]:
        self._guard.require(ctx, Permission.CAMPAIGN_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            result = self._campaigns(uow.session).list_page(ctx.org_id, page, status)
            catalog_repo = self._catalog(uow.session)
            members_repo = self._members(uow.session)
            items = []
            for campaign in result.items:
                action = catalog_repo.get(ctx.org_id, campaign.action_id)
                assert action is not None
                count = len(members_repo.list_for_campaign(ctx.org_id, campaign.id))
                items.append(campaign_to_dto(campaign, action, member_count=count))
            return Page.build(items=items, total=result.total, request=page)

    def list_members(self, ctx: AuthContext, campaign_id: UUID) -> list[CampaignMemberDTO]:
        self._guard.require(ctx, Permission.CAMPAIGN_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            customers_repo = self._customers(uow.session)
            members = self._members(uow.session).list_for_campaign(ctx.org_id, campaign_id)
            dtos = []
            for member in members:
                customer = customers_repo.get(ctx.org_id, member.customer_id)
                if customer is not None:
                    dtos.append(_member_dto(member, customer))
            return dtos

    def get_performance(self, ctx: AuthContext, campaign_id: UUID) -> CampaignPerformanceDTO:
        self._guard.require(ctx, Permission.CAMPAIGN_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            campaign = self._campaigns(uow.session).get(ctx.org_id, campaign_id)
            if campaign is None:
                raise NotFoundError("Campaign", str(campaign_id))
            members = self._members(uow.session).list_for_campaign(ctx.org_id, campaign_id)
            report = compute_performance(members, campaign.cost_per_customer)
            return CampaignPerformanceDTO(
                campaign_id=campaign_id,
                total_members=report.total_members,
                contacted_count=report.contacted_count,
                retained_count=report.retained_count,
                churned_count=report.churned_count,
                pending_count=report.pending_count,
                excluded_count=report.excluded_count,
                observed_retention_rate=report.observed_retention_rate,
                expected_retention_rate=report.expected_retention_rate,
                retention_lift=report.retention_lift,
                realized_revenue_saved=float(report.realized_revenue_saved),
                realized_cost=float(report.realized_cost),
                realized_roi=report.realized_roi,
                cost_per_retained=(
                    float(report.cost_per_retained)
                    if report.cost_per_retained is not None
                    else None
                ),
            )

    # --- Internals -----------------------------------------------------------

    def _transition(
        self,
        ctx: AuthContext,
        campaign_id: UUID,
        target: CampaignStatus,
        permission: Permission,
        audit_action: AuditAction,
        *,
        approver_id: UUID | None = None,
        approval_note: str | None = None,
    ) -> CampaignDTO:
        self._guard.require(ctx, permission)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            campaigns_repo = self._campaigns(uow.session)
            campaign = campaigns_repo.get(ctx.org_id, campaign_id)
            if campaign is None:
                raise NotFoundError("Campaign", str(campaign_id))
            CAMPAIGN_MACHINE.validate(campaign.status, target)
            campaign.status = target
            if approver_id is not None:
                campaign.approver_id = approver_id
            if approval_note is not None:
                campaign.approval_note = approval_note
            self._audit.record_in(
                uow.session,
                org_id=ctx.org_id,
                actor_id=ctx.user_id,
                action=audit_action,
                entity_type="campaign",
                entity_id=campaign.id,
                detail={"status": target.value},
            )
            if target is CampaignStatus.PENDING_APPROVAL:
                for recipient_id in recipients_with_roles(
                    self._users(uow.session), ctx.org_id, _APPROVER_ROLES
                ):
                    self._notifier.emit_in(
                        uow.session,
                        self._notifications,
                        org_id=ctx.org_id,
                        user_id=recipient_id,
                        notif_type=NotificationType.CAMPAIGN_APPROVAL_PENDING,
                        title=f"Campaign '{campaign.name}' awaiting approval",
                        body=f"Budget ${campaign.budget:,.2f}.",
                        link_entity_type="campaign",
                        link_entity_id=campaign.id,
                    )
            action = self._catalog(uow.session).get(ctx.org_id, campaign.action_id)
            assert action is not None
            member_count = len(
                self._members(uow.session).list_for_campaign(ctx.org_id, campaign.id)
            )
            dto = campaign_to_dto(campaign, action, member_count=member_count)
            uow.commit()
            return dto

    def _get_member_and_customer(
        self, session: Session, org_id: UUID, member_id: UUID
    ) -> tuple[CampaignMember, Customer]:
        member = self._members(session).get(org_id, member_id)
        if member is None:
            raise NotFoundError("CampaignMember", str(member_id))
        customer = self._customers(session).get(org_id, member.customer_id)
        if customer is None:
            raise NotFoundError("Customer", str(member.customer_id))
        return member, customer

    def _update_effectiveness(
        self,
        session: Session,
        org_id: UUID,
        campaign: Campaign,
        member: CampaignMember,
        outcome: CampaignOutcome,
        now: datetime,
    ) -> None:
        action = self._catalog(session).get(org_id, campaign.action_id)
        assert action is not None
        value_tier = customer_value_tier(self._memberships(session), org_id, member.customer_id)
        band = risk_band(float(member.baseline_churn_prob)).value
        self._effectiveness(session).record_outcome(
            org_id,
            campaign.action_id,
            SegmentScheme.VALUE.value,
            value_tier,
            band,
            retained=outcome is CampaignOutcome.RETAINED,
            prior_mean=float(action.default_success_prob),
            now=now,
        )


def _apply_outcome_label(customer: Customer, outcome: CampaignOutcome, now: datetime) -> None:
    """Close the loop onto ``customers`` (FR-CLL-04): a confirmed churn becomes
    the same ``churned_at``/``status`` signal the training pipeline already
    reads from imported billing data, so it labels future retraining runs
    without a separate outcomes-to-labels table. A ``RETAINED`` outcome needs
    no write — the customer already carries no ``churned_at``, which is
    exactly the survived-the-window negative label once the horizon elapses.
    Idempotent: never overwrites an earlier, already-recorded churn date.
    """
    if outcome is CampaignOutcome.CHURNED and customer.churned_at is None:
        customer.status = CustomerStatus.CHURNED
        customer.churned_at = now.date()


def build_campaign(
    *, org_id: UUID, owner_id: UUID, action_id: UUID, req: CreateCampaignRequest
) -> Campaign:
    """Pure entity construction, shared by ``create_campaign`` and the ROI
    simulator's ``to_campaign`` (M12) — each opens its own unit of work and
    calls this rather than one service calling the other (ARCHITECTURE.md
    section 13.4: exactly one transaction per use case)."""
    return Campaign(
        id=uuid4(),
        org_id=org_id,
        name=req.name,
        objective=req.objective,
        action_id=action_id,
        action_params=req.action_params,
        cohort_filter=req.cohort_filter.model_dump(mode="json"),
        budget=req.budget,
        cost_per_customer=req.cost_per_customer,
        status=CampaignStatus.DRAFT,
        owner_id=owner_id,
        starts_at=req.starts_at,
        ends_at=req.ends_at,
        observation_window_days=req.observation_window_days,
        simulation_id=req.simulation_id,
    )


def campaign_to_dto(campaign: Campaign, action: ActionCatalog, *, member_count: int) -> CampaignDTO:
    return CampaignDTO(
        id=campaign.id,
        name=campaign.name,
        objective=campaign.objective,
        action_code=action.code,
        action_name=action.name,
        action_params=dict(campaign.action_params),
        cohort_filter=dict(campaign.cohort_filter),
        budget=float(campaign.budget),
        cost_per_customer=float(campaign.cost_per_customer),
        status=campaign.status,
        owner_id=campaign.owner_id,
        approver_id=campaign.approver_id,
        approval_note=campaign.approval_note,
        starts_at=campaign.starts_at,
        ends_at=campaign.ends_at,
        observation_window_days=campaign.observation_window_days,
        simulation_id=campaign.simulation_id,
        member_count=member_count,
        created_at=campaign.created_at,
    )


def _member_dto(member: CampaignMember, customer: Customer) -> CampaignMemberDTO:
    return CampaignMemberDTO(
        id=member.id,
        campaign_id=member.campaign_id,
        customer_id=member.customer_id,
        external_customer_id=customer.external_customer_id,
        name=customer.name,
        baseline_churn_prob=float(member.baseline_churn_prob),
        baseline_mrr=float(member.baseline_mrr),
        contacted_at=member.contacted_at,
        action_delivered_at=member.action_delivered_at,
        outcome=member.outcome,
        outcome_recorded_at=member.outcome_recorded_at,
    )
