"""CustomerService: read access to the customer domain, including the full
Customer 360 view (FR-DASH-03). All reads are org-scoped and gated by
CUSTOMER_VIEW (all roles).

``get_customer_360`` assembles data other milestones already compute and
store — health history, the latest churn prediction (+ SHAP/root-cause
reshaping), the latest CLV estimate, the event timeline, recommendations,
and campaign history — by calling repositories directly inside its own
single unit of work, not by calling other services (ADR-0011 decision 1:
one transaction per use case).
"""

from __future__ import annotations

from collections.abc import Callable
from uuid import UUID

from sqlalchemy.orm import Session

from retainx.core.auth_context import AuthContext
from retainx.core.authz import AccessGuard, Permission
from retainx.core.exceptions import NotFoundError
from retainx.core.pagination import Page, PageRequest
from retainx.domain.interfaces.repositories import (
    ActionCatalogRepository,
    CampaignMemberRepository,
    CampaignRepository,
    ChurnPredictionRepository,
    ClvPredictionRepository,
    CustomerRepository,
    CustomerTimelineRepository,
    HealthScoreRepository,
    RecommendationRepository,
)
from retainx.domain.interfaces.uow import UnitOfWorkFactory
from retainx.domain.read_models import CustomerFilter
from retainx.features.churn.schemas import ChurnPredictionDTO
from retainx.features.clv.schemas import ClvPredictionDTO
from retainx.features.customers.schemas import (
    CampaignHistoryEntryDTO,
    Customer360DTO,
    CustomerDTO,
    CustomerStatsDTO,
    CustomerSummaryDTO,
    TimelineEntryDTO,
)
from retainx.features.health.schemas import HealthPointDTO
from retainx.features.recommendations.service import recommendation_to_dto
from retainx.features.root_cause.service import root_cause_dto_from_prediction

CustomerRepoFactory = Callable[[Session], CustomerRepository]
HealthScoreRepoFactory = Callable[[Session], HealthScoreRepository]
ChurnPredictionRepoFactory = Callable[[Session], ChurnPredictionRepository]
ClvPredictionRepoFactory = Callable[[Session], ClvPredictionRepository]
TimelineRepoFactory = Callable[[Session], CustomerTimelineRepository]
RecommendationRepoFactory = Callable[[Session], RecommendationRepository]
CatalogRepoFactory = Callable[[Session], ActionCatalogRepository]
CampaignRepoFactory = Callable[[Session], CampaignRepository]
CampaignMemberRepoFactory = Callable[[Session], CampaignMemberRepository]

_HEALTH_HISTORY_LIMIT = 30
_TIMELINE_LIMIT = 50


class CustomerService:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        customers: CustomerRepoFactory,
        guard: AccessGuard,
        health_scores: HealthScoreRepoFactory,
        churn_predictions: ChurnPredictionRepoFactory,
        clv_predictions: ClvPredictionRepoFactory,
        timeline: TimelineRepoFactory,
        recommendations: RecommendationRepoFactory,
        catalog: CatalogRepoFactory,
        campaigns: CampaignRepoFactory,
        campaign_members: CampaignMemberRepoFactory,
    ) -> None:
        self._uow_factory = uow_factory
        self._customers = customers
        self._guard = guard
        self._health_scores = health_scores
        self._churn_predictions = churn_predictions
        self._clv_predictions = clv_predictions
        self._timeline = timeline
        self._recommendations = recommendations
        self._catalog = catalog
        self._campaigns = campaigns
        self._campaign_members = campaign_members

    def list_customers(
        self, ctx: AuthContext, filter_: CustomerFilter, page: PageRequest
    ) -> Page[CustomerSummaryDTO]:
        self._guard.require(ctx, Permission.CUSTOMER_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            result = self._customers(uow.session).search(ctx.org_id, filter_, page)
            return Page(
                items=tuple(CustomerSummaryDTO.from_entity(c) for c in result.items),
                total=result.total,
                page=result.page,
                page_size=result.page_size,
            )

    def get_customer(self, ctx: AuthContext, customer_id: UUID) -> CustomerDTO:
        self._guard.require(ctx, Permission.CUSTOMER_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            customer = self._customers(uow.session).get(ctx.org_id, customer_id)
            if customer is None:
                raise NotFoundError("Customer", str(customer_id))
            return CustomerDTO.from_entity(customer)

    def stats(self, ctx: AuthContext) -> CustomerStatsDTO:
        self._guard.require(ctx, Permission.CUSTOMER_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            by_status = dict(self._customers(uow.session).count_by_status(ctx.org_id))
            return CustomerStatsDTO(total=sum(by_status.values()), by_status=by_status)

    def get_customer_360(self, ctx: AuthContext, customer_id: UUID) -> Customer360DTO:
        self._guard.require(ctx, Permission.CUSTOMER_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            customer = self._customers(uow.session).get(ctx.org_id, customer_id)
            if customer is None:
                raise NotFoundError("Customer", str(customer_id))

            health_trend = [
                HealthPointDTO.from_entity(row)
                for row in self._health_scores(uow.session).history_for_customer(
                    ctx.org_id, customer_id, _HEALTH_HISTORY_LIMIT
                )
            ]

            prediction = self._churn_predictions(uow.session).latest_for_customer(
                ctx.org_id, customer_id
            )
            latest_prediction = (
                ChurnPredictionDTO.from_entity(prediction) if prediction is not None else None
            )
            root_cause = (
                root_cause_dto_from_prediction(prediction) if prediction is not None else None
            )

            clv = self._clv_predictions(uow.session).latest_for_customer(ctx.org_id, customer_id)
            latest_clv = ClvPredictionDTO.from_entity(clv) if clv is not None else None

            timeline = [
                TimelineEntryDTO(
                    kind=e.kind, occurred_at=e.occurred_at, summary=e.summary, detail=e.detail
                )
                for e in self._timeline(uow.session).list_for_customer(
                    ctx.org_id, customer_id, _TIMELINE_LIMIT
                )
            ]

            catalog_repo = self._catalog(uow.session)
            recommendations = []
            for rec in self._recommendations(uow.session).latest_for_customer(
                ctx.org_id, customer_id
            ):
                action = catalog_repo.get(ctx.org_id, rec.action_id)
                if action is not None:
                    recommendations.append(recommendation_to_dto(rec, action))

            campaigns_repo = self._campaigns(uow.session)
            campaign_history = []
            for member in self._campaign_members(uow.session).list_for_customer(
                ctx.org_id, customer_id
            ):
                campaign = campaigns_repo.get(ctx.org_id, member.campaign_id)
                if campaign is not None:
                    campaign_history.append(
                        CampaignHistoryEntryDTO(
                            campaign_id=campaign.id,
                            campaign_name=campaign.name,
                            campaign_status=campaign.status,
                            contacted_at=member.contacted_at,
                            outcome=member.outcome,
                            outcome_recorded_at=member.outcome_recorded_at,
                        )
                    )

            return Customer360DTO(
                profile=CustomerDTO.from_entity(customer),
                health_trend=health_trend,
                latest_prediction=latest_prediction,
                root_cause=root_cause,
                latest_clv=latest_clv,
                timeline=timeline,
                recommendations=recommendations,
                campaign_history=campaign_history,
            )
