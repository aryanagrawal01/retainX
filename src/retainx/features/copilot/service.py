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

import logging
from collections.abc import Callable

from sqlalchemy.orm import Session

from retainx.core.auth_context import AuthContext
from retainx.core.authz import AccessGuard, Permission
from retainx.core.exceptions import CopilotCannotAnswerError, NotFoundError
from retainx.core.pagination import PageRequest
from retainx.core.time import Clock
from retainx.domain.enums import CampaignStatus
from retainx.domain.interfaces.repositories import MetricEventRepository
from retainx.domain.interfaces.uow import UnitOfWorkFactory
from retainx.domain.read_models import CustomerFilter
from retainx.features.campaigns.service import CampaignService
from retainx.features.churn.inference import ChurnScoringService
from retainx.features.clv.service import ClvService
from retainx.features.copilot.gemini_client import GeminiClient, GeminiUnavailableError
from retainx.features.copilot.intents import (
    INTENT_REGISTRY,
    Intent,
    classify,
    extract_breakdown_dimension,
    extract_capitalized_phrases,
    extract_segment_scheme,
    extract_top_n,
    intent_options,
    looks_like_customer_explanation,
)
from retainx.features.copilot.resolvers import (
    Answer,
    resolve_campaign_performance,
    resolve_churn_drivers,
    resolve_clv_rankings,
    resolve_customer_explanation,
    resolve_health_distribution,
    resolve_revenue_at_risk,
    resolve_segment_stats,
    resolve_top_at_risk_customers,
)
from retainx.features.copilot.schemas import CitationDTO, CopilotAnswerDTO, SupportedQuestionDTO
from retainx.features.customers.service import CustomerService
from retainx.features.health.service import HealthService
from retainx.features.metrics.names import MetricName
from retainx.features.metrics.service import MetricsWriter
from retainx.features.revenue_risk.service import RevenueRiskService
from retainx.features.root_cause.service import RootCauseService
from retainx.features.segmentation.service import SegmentationService

_CAMPAIGN_LIMIT = 5
_CUSTOMER_MATCH_CANDIDATES = 3

MetricEventRepoFactory = Callable[[Session], MetricEventRepository]

logger = logging.getLogger(__name__)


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
        customers: CustomerService,
        metric_events: MetricEventRepoFactory,
        metrics: MetricsWriter,
        guard: AccessGuard,
        clock: Clock,
        gemini: GeminiClient | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._revenue_risk = revenue_risk
        self._root_cause = root_cause
        self._segmentation = segmentation
        self._campaigns = campaigns
        self._health = health
        self._clv = clv
        self._churn = churn
        self._customers = customers
        self._metric_events = metric_events
        self._metrics = metrics
        self._guard = guard
        self._clock = clock
        self._gemini = gemini

    def ask(self, ctx: AuthContext, question: str) -> CopilotAnswerDTO:
        self._guard.require(ctx, Permission.COPILOT_ASK)

        customer_answer = self._try_resolve_customer_explanation(ctx, question)
        if customer_answer is not None:
            answer, citations = customer_answer
            return self._finish(ctx, question, Intent.CUSTOMER_EXPLANATION, answer, citations)

        intent = classify(question)
        if intent is None:
            intent = self._classify_with_gemini(question)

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
        return self._finish(ctx, question, intent, answer, citations)

    def _finish(
        self,
        ctx: AuthContext,
        question: str,
        intent: Intent,
        answer: str,
        citations: tuple[CitationDTO, ...],
    ) -> CopilotAnswerDTO:
        answer = self._phrase_with_gemini(question, answer)
        self._record_metric(ctx, MetricName.COPILOT_ANSWERED)
        return CopilotAnswerDTO(
            question=question, intent=intent.value, answer=answer, citations=citations
        )

    def _classify_with_gemini(self, question: str) -> Intent | None:
        """When the deterministic keyword matcher finds nothing, ask Gemini
        to pick among the *same* fixed set of intents (FR-COP-01: it can
        only choose an existing, already-grounded intent, never invent
        one). Best-effort: any Gemini failure just means no fallback, not
        a broken request."""
        if self._gemini is None:
            return None
        try:
            slug = self._gemini.classify_intent(question, intent_options())
        except GeminiUnavailableError:
            logger.warning("Gemini intent classification unavailable", exc_info=True)
            return None
        return Intent(slug) if slug is not None else None

    def _phrase_with_gemini(self, question: str, grounded_answer: str) -> str:
        """Best-effort natural-language polish of an already-grounded
        answer. Gemini is given the resolved facts as the only source of
        truth and is never allowed to add numbers; on any failure the
        original deterministic answer is returned unchanged."""
        if self._gemini is None:
            return grounded_answer
        try:
            polished = self._gemini.phrase_answer(question, grounded_answer)
        except GeminiUnavailableError:
            logger.warning("Gemini answer phrasing unavailable", exc_info=True)
            return grounded_answer
        return polished or grounded_answer

    def _try_resolve_customer_explanation(self, ctx: AuthContext, question: str) -> Answer | None:
        """Handles "Why is <customer> high risk/churn?"-style questions by
        matching a capitalized phrase in the question against a real stored
        customer, then grounding the answer in that customer's actual
        churn prediction and root-cause data (Customer 360, already
        computed elsewhere — never invented here)."""
        if not looks_like_customer_explanation(question):
            return None
        for phrase in extract_capitalized_phrases(question)[:_CUSTOMER_MATCH_CANDIDATES]:
            page = self._customers.list_customers(
                ctx, CustomerFilter(query=phrase), PageRequest(page=1, page_size=1)
            )
            if not page.items:
                continue
            customer_id = page.items[0].id
            try:
                view = self._customers.get_customer_360(ctx, customer_id)
            except NotFoundError:
                continue
            return resolve_customer_explanation(
                view.profile, view.latest_prediction, view.root_cause
            )
        return None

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
