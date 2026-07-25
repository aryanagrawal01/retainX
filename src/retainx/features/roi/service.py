"""RoiSimulatorService: what-if scenario math, saved scenarios, comparison,
and conversion to a draft campaign (ARCHITECTURE.md section 3.15, FR-ROI).

``to_campaign`` builds a ``Campaign`` directly via the same
``build_campaign``/``campaign_to_dto`` pure functions ``CampaignService``
uses, rather than calling ``CampaignService`` itself — every service opens
exactly one unit of work per use case (ADR-0011 decision 1); a
service-to-service call would open a second, unrelated transaction
mid-flight.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from retainx.core.auth_context import AuthContext
from retainx.core.authz import AccessGuard, Permission
from retainx.core.exceptions import NotFoundError
from retainx.core.time import Clock
from retainx.domain.entities import ActionCatalog, RoiScenario
from retainx.domain.interfaces.repositories import (
    ActionCatalogRepository,
    ActionEffectivenessRepository,
    CampaignRepository,
    ChurnPredictionRepository,
    CustomerRepository,
    RoiScenarioRepository,
)
from retainx.domain.interfaces.uow import UnitOfWorkFactory
from retainx.domain.read_models import CustomerFilter
from retainx.features.audit.actions import AuditAction
from retainx.features.audit.service import AuditWriter
from retainx.features.campaigns.schemas import CampaignDTO, CreateCampaignRequest
from retainx.features.campaigns.service import build_campaign, campaign_to_dto
from retainx.features.customers.cohort import resolve_cohort
from retainx.features.recommendations.scoring import bayesian_success_rate
from retainx.features.roi.schemas import (
    BandResultDTO,
    ScenarioComparisonDTO,
    ScenarioDTO,
    ScenarioRequest,
    ScenarioResultDTO,
)
from retainx.features.roi.simulation import SimulationResult, simulate

CatalogRepoFactory = Callable[[Session], ActionCatalogRepository]
CustomerRepoFactory = Callable[[Session], CustomerRepository]
ChurnPredictionRepoFactory = Callable[[Session], ChurnPredictionRepository]
EffectivenessRepoFactory = Callable[[Session], ActionEffectivenessRepository]
ScenarioRepoFactory = Callable[[Session], RoiScenarioRepository]
CampaignRepoFactory = Callable[[Session], CampaignRepository]


class RoiSimulatorService:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        scenarios: ScenarioRepoFactory,
        campaigns: CampaignRepoFactory,
        customers: CustomerRepoFactory,
        churn_predictions: ChurnPredictionRepoFactory,
        catalog: CatalogRepoFactory,
        effectiveness: EffectivenessRepoFactory,
        audit: AuditWriter,
        guard: AccessGuard,
        clock: Clock,
    ) -> None:
        self._uow_factory = uow_factory
        self._scenarios = scenarios
        self._campaigns = campaigns
        self._customers = customers
        self._churn_predictions = churn_predictions
        self._catalog = catalog
        self._effectiveness = effectiveness
        self._audit = audit
        self._guard = guard
        self._clock = clock

    def simulate(self, ctx: AuthContext, req: ScenarioRequest) -> ScenarioResultDTO:
        self._guard.require(ctx, Permission.ROI_SIMULATE)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            action = self._catalog(uow.session).get_by_code(ctx.org_id, req.action_code)
            if action is None:
                raise NotFoundError("ActionCatalog", req.action_code)

            cohort_filter = CustomerFilter(
                query=req.cohort_filter.query,
                status=req.cohort_filter.status,
                region=req.cohort_filter.region,
                product=req.cohort_filter.product,
            )
            customers = resolve_cohort(self._customers(uow.session), ctx.org_id, cohort_filter)
            churn_repo = self._churn_predictions(uow.session)
            cohort: list[tuple[Decimal, Decimal]] = []
            for customer in customers:
                latest = churn_repo.latest_for_customer(ctx.org_id, customer.id)
                probability = latest.probability if latest is not None else Decimal("0")
                cohort.append((customer.mrr, probability))

            if req.expected_uplift is not None:
                base_uplift = req.expected_uplift
                uplift_is_default = False
            else:
                base_uplift = self._default_uplift(uow.session, ctx.org_id, action)
                uplift_is_default = True

            result = simulate(cohort, req.cost_per_customer, req.fixed_cost, base_uplift)
            return _result_to_dto(result, action, uplift_is_default)

    def save_scenario(
        self, ctx: AuthContext, name: str, req: ScenarioRequest, result: ScenarioResultDTO
    ) -> ScenarioDTO:
        self._guard.require(ctx, Permission.ROI_SIMULATE)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            scenario = RoiScenario(
                id=uuid4(),
                org_id=ctx.org_id,
                name=name,
                created_by=ctx.user_id,
                inputs=req.model_dump(mode="json"),
                results=result.model_dump(mode="json"),
            )
            self._scenarios(uow.session).add(scenario)
            self._audit.record_in(
                uow.session,
                org_id=ctx.org_id,
                actor_id=ctx.user_id,
                action=AuditAction.ROI_SCENARIO_SAVED,
                entity_type="roi_scenario",
                entity_id=scenario.id,
                detail={"name": name, "action_code": req.action_code},
            )
            uow.commit()
            return _scenario_to_dto(scenario)

    def list_scenarios(self, ctx: AuthContext) -> list[ScenarioDTO]:
        self._guard.require(ctx, Permission.ROI_SIMULATE)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            scenarios = self._scenarios(uow.session).list_all(ctx.org_id)
            return [_scenario_to_dto(s) for s in scenarios]

    def compare(self, ctx: AuthContext, scenario_ids: Sequence[UUID]) -> ScenarioComparisonDTO:
        self._guard.require(ctx, Permission.ROI_SIMULATE)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            repo = self._scenarios(uow.session)
            dtos: list[ScenarioDTO] = []
            for scenario_id in scenario_ids:
                scenario = repo.get(ctx.org_id, scenario_id)
                if scenario is None:
                    raise NotFoundError("RoiScenario", str(scenario_id))
                dtos.append(_scenario_to_dto(scenario))
            return ScenarioComparisonDTO(scenarios=tuple(dtos))

    def to_campaign(self, ctx: AuthContext, scenario_id: UUID) -> CampaignDTO:
        self._guard.require(ctx, Permission.ROI_SIMULATE)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            scenario = self._scenarios(uow.session).get(ctx.org_id, scenario_id)
            if scenario is None:
                raise NotFoundError("RoiScenario", str(scenario_id))
            req = ScenarioRequest.model_validate(scenario.inputs)
            result = ScenarioResultDTO.model_validate(scenario.results)
            action = self._catalog(uow.session).get_by_code(ctx.org_id, req.action_code)
            if action is None:
                raise NotFoundError("ActionCatalog", req.action_code)

            create_req = CreateCampaignRequest(
                name=f"Campaign from scenario: {scenario.name}",
                objective=f"Converted from ROI scenario '{scenario.name}'",
                action_code=req.action_code,
                cohort_filter=req.cohort_filter,
                budget=Decimal(str(round(result.campaign_cost, 2))),
                cost_per_customer=req.cost_per_customer,
                simulation_id=scenario.id,
            )
            campaign = build_campaign(
                org_id=ctx.org_id, owner_id=ctx.user_id, action_id=action.id, req=create_req
            )
            self._campaigns(uow.session).add(campaign)
            self._audit.record_in(
                uow.session,
                org_id=ctx.org_id,
                actor_id=ctx.user_id,
                action=AuditAction.ROI_SCENARIO_CONVERTED,
                entity_type="campaign",
                entity_id=campaign.id,
                detail={"scenario_id": str(scenario_id)},
            )
            uow.commit()
            return campaign_to_dto(campaign, action, member_count=0)

    def _default_uplift(self, session: Session, org_id: UUID, action: ActionCatalog) -> float:
        """FR-ROI-01: uplift defaults from historical action effectiveness —
        the Bayesian rate over *every* segment/risk-band bucket recorded for
        this action, regressing to the catalog prior with zero attempts."""
        rows = self._effectiveness(session).list_for_action(org_id, action.id)
        total_attempts = sum(row.attempts for row in rows)
        total_successes = sum(row.successes for row in rows)
        return bayesian_success_rate(
            total_attempts, total_successes, float(action.default_success_prob)
        )


def _result_to_dto(
    result: SimulationResult, action: ActionCatalog, uplift_is_default: bool
) -> ScenarioResultDTO:
    return ScenarioResultDTO(
        cohort_size=result.cohort_size,
        action_code=action.code,
        action_name=action.name,
        base_uplift=result.base_uplift,
        uplift_is_default=uplift_is_default,
        campaign_cost=float(result.campaign_cost),
        bands=tuple(
            BandResultDTO(
                band=band.band,
                uplift=band.uplift,
                expected_customers_retained=band.expected_customers_retained,
                revenue_saved=float(band.revenue_saved),
                campaign_cost=float(band.campaign_cost),
                net_gain=float(band.net_gain),
                roi_pct=band.roi_pct,
            )
            for band in result.bands
        ),
        break_even_uplift=result.break_even_uplift,
    )


def _scenario_to_dto(scenario: RoiScenario) -> ScenarioDTO:
    return ScenarioDTO(
        id=scenario.id,
        name=scenario.name,
        request=ScenarioRequest.model_validate(scenario.inputs),
        result=ScenarioResultDTO.model_validate(scenario.results),
        created_at=scenario.created_at,
    )
