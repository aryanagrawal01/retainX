"""CopilotService: grounded natural-language Q&A over already-computed
metrics (ARCHITECTURE.md section 16.3, FR-COP). Deliberately not an LLM —
``intents.classify`` is a fixed keyword matcher, and every answer's numbers
come straight from another service's read-only accessor method, never
invented (FR-COP-01/03).

**Architectural note (exception to ADR-0011 decision 1):** every other
service opens exactly one unit of work per use case, calling repositories
directly rather than other services, to avoid nested mutating transactions.
``CopilotService`` intentionally breaks that pattern and calls other
services' `get_*` methods directly. This is safe here specifically because:
(a) every method it calls is a pure read with no mutation, so there is no
commit/rollback interleaving risk a nested transaction would normally
create; and (b) reusing each service's own permission guard is what makes
Copilot answers naturally role-filtered per UC-13 ("Any authenticated user,
role-filtered data") without a second, easily-drifting permission map living
inside this service. Duplicating seven services' read logic here instead
would be pure risk for no benefit.
"""

from __future__ import annotations

from collections.abc import Callable

from sqlalchemy.orm import Session

from retainx.core.auth_context import AuthContext
from retainx.core.authz import AccessGuard, Permission
from retainx.core.exceptions import CopilotCannotAnswerError
from retainx.core.pagination import PageRequest
from retainx.core.time import Clock
from retainx.domain.enums import CampaignStatus
from retainx.domain.interfaces.repositories import MetricEventRepository
from retainx.domain.interfaces.uow import UnitOfWorkFactory
from retainx.features.campaigns.service import CampaignService
from retainx.features.churn.inference import ChurnScoringService
from retainx.features.clv.service import ClvService
from retainx.features.copilot.intents import (
    INTENT_REGISTRY,
    Intent,
    classify,
    extract_breakdown_dimension,
    extract_segment_scheme,
    extract_top_n,
)
from retainx.features.copilot.resolvers import (
    Answer,
    resolve_campaign_performance,
    resolve_churn_drivers,
    resolve_clv_rankings,
    resolve_health_distribution,
    resolve_revenue_at_risk,
    resolve_segment_stats,
    resolve_top_at_risk_customers,
)
from retainx.features.copilot.schemas import CopilotAnswerDTO, SupportedQuestionDTO
from retainx.features.health.service import HealthService
from retainx.features.metrics.names import MetricName
from retainx.features.metrics.service import MetricsWriter
from retainx.features.revenue_risk.service import RevenueRiskService
from retainx.features.root_cause.service import RootCauseService
from retainx.features.segmentation.service import SegmentationService

_CAMPAIGN_LIMIT = 5

MetricEventRepoFactory = Callable[[Session], MetricEventRepository]


class CopilotService:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        revenue_risk: RevenueRiskService,
        root_cause: RootCauseService,
        segmentation: SegmentationService,
        campaigns: CampaignService,
        health: HealthService,
        clv: ClvService,
        churn: ChurnScoringService,
        metric_events: MetricEventRepoFactory,
        metrics: MetricsWriter,
        guard: AccessGuard,
        clock: Clock,
    ) -> None:
        self._uow_factory = uow_factory
        self._revenue_risk = revenue_risk
        self._root_cause = root_cause
        self._segmentation = segmentation
        self._campaigns = campaigns
        self._health = health
        self._clv = clv
        self._churn = churn
        self._metric_events = metric_events
        self._metrics = metrics
        self._guard = guard
        self._clock = clock

    def ask(self, ctx: AuthContext, question: str) -> CopilotAnswerDTO:
        self._guard.require(ctx, Permission.COPILOT_ASK)
        intent = classify(question)
        if intent is None:
            self._record_metric(ctx, MetricName.COPILOT_CANNOT_ANSWER)
            raise CopilotCannotAnswerError(
                question,
                "a supported question type — see the supported-questions list for examples",
            )
        try:
            answer, citations = self._resolve(ctx, intent, question)
        except CopilotCannotAnswerError:
            self._record_metric(ctx, MetricName.COPILOT_CANNOT_ANSWER)
            raise
        self._record_metric(ctx, MetricName.COPILOT_ANSWERED)
        return CopilotAnswerDTO(
            question=question, intent=intent.value, answer=answer, citations=citations
        )

    def _record_metric(self, ctx: AuthContext, metric: MetricName) -> None:
        """A single-purpose, self-contained transaction — not nested with
        anything else, so this doesn't reintroduce the nested-uow risk
        ADR-0011 warns about; it is the one piece of state this service
        itself owns."""
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            self._metrics.record_in(
                uow.session,
                self._metric_events,
                org_id=ctx.org_id,
                metric=metric,
                now=self._clock.now(),
            )
            uow.commit()

    def list_supported_questions(self, ctx: AuthContext) -> list[SupportedQuestionDTO]:
        self._guard.require(ctx, Permission.COPILOT_ASK)
        return [
            SupportedQuestionDTO(
                intent=spec.intent.value, example=spec.example, description=spec.description
            )
            for spec in INTENT_REGISTRY
        ]

    def _resolve(self, ctx: AuthContext, intent: Intent, question: str) -> Answer:
        resolver = {
            Intent.REVENUE_AT_RISK: self._resolve_revenue_at_risk,
            Intent.TOP_AT_RISK_CUSTOMERS: self._resolve_top_at_risk_customers,
            Intent.CHURN_DRIVERS: self._resolve_churn_drivers,
            Intent.SEGMENT_STATS: self._resolve_segment_stats,
            Intent.CAMPAIGN_PERFORMANCE: self._resolve_campaign_performance,
            Intent.HEALTH_DISTRIBUTION: self._resolve_health_distribution,
            Intent.CLV_RANKINGS: self._resolve_clv_rankings,
        }[intent]
        return resolver(ctx, question)

    def _resolve_revenue_at_risk(self, ctx: AuthContext, question: str) -> Answer:
        snapshot = self._revenue_risk.get_latest(ctx)
        dimension = extract_breakdown_dimension(question)
        breakdown = self._revenue_risk.get_breakdown(ctx, dimension) if dimension else None
        return resolve_revenue_at_risk(snapshot, breakdown, dimension)

    def _resolve_top_at_risk_customers(self, ctx: AuthContext, question: str) -> Answer:
        limit = extract_top_n(question)
        queue = self._revenue_risk.get_at_risk_queue(ctx, limit)
        as_of = self._churn.get_summary(ctx).last_run_at
        return resolve_top_at_risk_customers(queue, as_of)

    def _resolve_churn_drivers(self, ctx: AuthContext, _question: str) -> Answer:
        drivers = self._root_cause.get_org_drivers(ctx)
        as_of = self._churn.get_summary(ctx).last_run_at
        return resolve_churn_drivers(drivers, as_of)

    def _resolve_segment_stats(self, ctx: AuthContext, question: str) -> Answer:
        scheme = extract_segment_scheme(question)
        stats = self._segmentation.get_scheme_stats(ctx, scheme)
        return resolve_segment_stats(stats)

    def _resolve_campaign_performance(self, ctx: AuthContext, _question: str) -> Answer:
        page = self._campaigns.list_campaigns(
            ctx, PageRequest(page=1, page_size=_CAMPAIGN_LIMIT), status=CampaignStatus.ACTIVE
        )
        campaigns = list(page.items)
        if not campaigns:
            page = self._campaigns.list_campaigns(
                ctx, PageRequest(page=1, page_size=_CAMPAIGN_LIMIT)
            )
            campaigns = list(page.items)
        performances = [self._campaigns.get_performance(ctx, c.id) for c in campaigns]
        return resolve_campaign_performance(campaigns, performances)

    def _resolve_health_distribution(self, ctx: AuthContext, _question: str) -> Answer:
        distribution = self._health.get_distribution(ctx)
        return resolve_health_distribution(distribution)

    def _resolve_clv_rankings(self, ctx: AuthContext, question: str) -> Answer:
        limit = extract_top_n(question)
        rankings = self._clv.get_top_by_retention_value(ctx, limit)
        as_of = self._churn.get_summary(ctx).last_run_at
        return resolve_clv_rankings(rankings, as_of)
