"""RecommendationService: candidate generation, Bayesian scoring, business-
rule filtering, and ranking — the full section 16.1 pipeline in one
transaction per use case (FR-REC).

Reads business rules directly via ``BusinessRuleRepository`` and calls the
pure ``business_rules.evaluator.evaluate`` function itself, rather than
calling ``BusinessRuleService`` — services in this codebase each own exactly
one unit of work per use case (ARCHITECTURE.md section 13.4); a cross-service
call would open a second, unrelated transaction.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from retainx.core.auth_context import AuthContext
from retainx.core.authz import AccessGuard, Permission
from retainx.core.exceptions import NotFoundError
from retainx.core.time import Clock
from retainx.domain.entities import ActionCatalog, BusinessRule, ChurnPrediction, Recommendation
from retainx.domain.enums import RecommendationStatus, SegmentScheme
from retainx.domain.interfaces.repositories import (
    ActionCatalogRepository,
    ActionEffectivenessRepository,
    BusinessRuleRepository,
    ChurnPredictionRepository,
    ClvPredictionRepository,
    CustomerRepository,
    MetricEventRepository,
    RecommendationRepository,
    SegmentMembershipRepository,
)
from retainx.domain.interfaces.uow import UnitOfWorkFactory
from retainx.features.audit.actions import AuditAction
from retainx.features.audit.service import AuditWriter
from retainx.features.business_rules.defaults import ensure_default_rules
from retainx.features.business_rules.evaluator import (
    AppliedRule,
    RecommendationCandidate,
    RuleDef,
    evaluate,
)
from retainx.features.metrics.names import MetricName
from retainx.features.metrics.service import MetricsWriter
from retainx.features.recommendations.affinity import candidate_action_codes
from retainx.features.recommendations.defaults import ensure_default_actions
from retainx.features.recommendations.schemas import RecommendationDTO, RecommendationRunDTO
from retainx.features.recommendations.scoring import bayesian_success_rate, expected_net_value
from retainx.features.root_cause.taxonomy import REASON_LABELS
from retainx.features.segmentation.lookup import customer_value_tier

CatalogRepoFactory = Callable[[Session], ActionCatalogRepository]
RuleRepoFactory = Callable[[Session], BusinessRuleRepository]
EffectivenessRepoFactory = Callable[[Session], ActionEffectivenessRepository]
RecommendationRepoFactory = Callable[[Session], RecommendationRepository]
ChurnPredictionRepoFactory = Callable[[Session], ChurnPredictionRepository]
ClvPredictionRepoFactory = Callable[[Session], ClvPredictionRepository]
CustomerRepoFactory = Callable[[Session], CustomerRepository]
MetricEventRepoFactory = Callable[[Session], MetricEventRepository]
MembershipRepoFactory = Callable[[Session], SegmentMembershipRepository]

TOP_N = 3

_ScoredCandidate = tuple[
    Decimal, float, ActionCatalog, RecommendationCandidate, tuple[AppliedRule, ...]
]


class RecommendationService:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        churn_predictions: ChurnPredictionRepoFactory,
        clv_predictions: ClvPredictionRepoFactory,
        customers: CustomerRepoFactory,
        memberships: MembershipRepoFactory,
        catalog: CatalogRepoFactory,
        rules: RuleRepoFactory,
        effectiveness: EffectivenessRepoFactory,
        recommendations: RecommendationRepoFactory,
        metric_events: MetricEventRepoFactory,
        metrics: MetricsWriter,
        audit: AuditWriter,
        guard: AccessGuard,
        clock: Clock,
    ) -> None:
        self._uow_factory = uow_factory
        self._churn_predictions = churn_predictions
        self._clv_predictions = clv_predictions
        self._customers = customers
        self._memberships = memberships
        self._catalog = catalog
        self._rules = rules
        self._effectiveness = effectiveness
        self._recommendations = recommendations
        self._metric_events = metric_events
        self._metrics = metrics
        self._audit = audit
        self._guard = guard
        self._clock = clock

    # --- Generation ------------------------------------------------------------

    def generate_for_customer(self, ctx: AuthContext, customer_id: UUID) -> list[RecommendationDTO]:
        self._guard.require(ctx, Permission.RECOMMENDATION_RUN)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            if self._customers(uow.session).get(ctx.org_id, customer_id) is None:
                raise NotFoundError("Customer", str(customer_id))
            prediction = self._churn_predictions(uow.session).latest_for_customer(
                ctx.org_id, customer_id
            )
            if prediction is None:
                uow.commit()
                return []
            now = self._clock.now()
            pairs = self._generate(uow.session, ctx.org_id, prediction, now, ctx.user_id)
            recs_repo = self._recommendations(uow.session)
            recs_repo.supersede_proposed_for_customer(ctx.org_id, customer_id)
            recs_repo.add_batch([r for r, _ in pairs])
            self._audit.record_in(
                uow.session,
                org_id=ctx.org_id,
                actor_id=ctx.user_id,
                action=AuditAction.RECOMMENDATIONS_GENERATED,
                entity_type="customer",
                entity_id=customer_id,
                detail={"count": len(pairs)},
            )
            dtos = [recommendation_to_dto(rec, action) for rec, action in pairs]
            uow.commit()
            return dtos

    def generate_batch(self, ctx: AuthContext) -> RecommendationRunDTO:
        self._guard.require(ctx, Permission.RECOMMENDATION_RUN)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            predictions = self._churn_predictions(uow.session).latest_per_customer(ctx.org_id)
            now = self._clock.now()
            recs_repo = self._recommendations(uow.session)
            total_recs = 0
            customers_with = 0
            for prediction in predictions:
                pairs = self._generate(uow.session, ctx.org_id, prediction, now, ctx.user_id)
                if pairs:
                    recs_repo.supersede_proposed_for_customer(ctx.org_id, prediction.customer_id)
                    recs_repo.add_batch([r for r, _ in pairs])
                    total_recs += len(pairs)
                    customers_with += 1
            total_customers = sum(self._customers(uow.session).count_by_status(ctx.org_id).values())
            self._audit.record_in(
                uow.session,
                org_id=ctx.org_id,
                actor_id=ctx.user_id,
                action=AuditAction.RECOMMENDATIONS_GENERATED,
                detail={
                    "customers_with_recommendations": customers_with,
                    "total_recommendations": total_recs,
                },
            )
            dto = RecommendationRunDTO(
                generated_at=now,
                total_customers=len(predictions),
                customers_with_recommendations=customers_with,
                total_recommendations=total_recs,
                skipped_no_prediction=max(0, total_customers - len(predictions)),
            )
            uow.commit()
            return dto

    # --- Actions ---------------------------------------------------------------

    def accept(self, ctx: AuthContext, recommendation_id: UUID) -> RecommendationDTO:
        return self._set_status(ctx, recommendation_id, "accepted")

    def dismiss(self, ctx: AuthContext, recommendation_id: UUID, reason: str) -> RecommendationDTO:
        return self._set_status(ctx, recommendation_id, "dismissed", reason=reason)

    def get_customer_recommendations(
        self, ctx: AuthContext, customer_id: UUID
    ) -> list[RecommendationDTO]:
        self._guard.require(ctx, Permission.RECOMMENDATION_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            catalog_repo = self._catalog(uow.session)
            recs = self._recommendations(uow.session).latest_for_customer(ctx.org_id, customer_id)
            dtos = []
            for rec in recs:
                action = catalog_repo.get(ctx.org_id, rec.action_id)
                if action is not None:
                    dtos.append(recommendation_to_dto(rec, action))
            return dtos

    # --- Internals ---------------------------------------------------------

    def _set_status(
        self, ctx: AuthContext, recommendation_id: UUID, status: str, reason: str | None = None
    ) -> RecommendationDTO:
        self._guard.require(ctx, Permission.RECOMMENDATION_RUN)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            recs_repo = self._recommendations(uow.session)
            rec = recs_repo.get(ctx.org_id, recommendation_id)
            if rec is None:
                raise NotFoundError("Recommendation", str(recommendation_id))
            new_status = RecommendationStatus(status)
            recs_repo.update_status(ctx.org_id, recommendation_id, new_status)
            action = self._catalog(uow.session).get(ctx.org_id, rec.action_id)
            assert action is not None
            audit_action = (
                AuditAction.RECOMMENDATION_ACCEPTED
                if new_status.value == "accepted"
                else AuditAction.RECOMMENDATION_DISMISSED
            )
            detail: dict[str, object] = {"customer_id": str(rec.customer_id)}
            if reason is not None:
                detail["reason"] = reason
            self._audit.record_in(
                uow.session,
                org_id=ctx.org_id,
                actor_id=ctx.user_id,
                action=audit_action,
                entity_type="recommendation",
                entity_id=recommendation_id,
                detail=detail,
            )
            dto = recommendation_to_dto(rec, action)
            uow.commit()
            return dto

    def _generate(
        self,
        session: Session,
        org_id: UUID,
        prediction: ChurnPrediction,
        now: datetime,
        created_by: UUID,
    ) -> list[tuple[Recommendation, ActionCatalog]]:
        catalog_repo = self._catalog(session)
        ensure_default_actions(catalog_repo, org_id)
        rules_repo = self._rules(session)
        ensure_default_rules(rules_repo, org_id, created_by)
        # Sessions are not autoflushed (infrastructure/db/session.py); the
        # lazy-seed inserts above must be visible to the reads that follow.
        session.flush()

        catalog_by_code = {a.code: a for a in catalog_repo.list_active(org_id)}
        candidate_codes = candidate_action_codes(prediction.reason_codes)
        if not candidate_codes:
            return []

        value_tier = customer_value_tier(self._memberships(session), org_id, prediction.customer_id)
        clv = self._clv_predictions(session).latest_for_customer(org_id, prediction.customer_id)
        retention_value = clv.retention_value if clv is not None else Decimal("0")

        rule_defs = _rule_defs(rules_repo.list_active_ordered(org_id))
        risk_band = prediction.risk_band.value

        scored: list[_ScoredCandidate] = []
        for code in candidate_codes:
            action = catalog_by_code.get(code)
            if action is None:
                continue
            effectiveness = self._effectiveness(session).get(
                org_id, action.id, SegmentScheme.VALUE.value, value_tier, risk_band
            )
            success_prob = bayesian_success_rate(
                effectiveness.attempts if effectiveness else 0,
                effectiveness.successes if effectiveness else 0,
                float(action.default_success_prob),
            )
            candidate = RecommendationCandidate(
                action_code=code, value_tier=value_tier, risk_band=risk_band
            )
            result = evaluate(rule_defs, candidate)
            if result.blocked:
                self._metrics.record_in(
                    session,
                    self._metric_events,
                    org_id=org_id,
                    metric=MetricName.RULE_BLOCK,
                    now=now,
                )
                continue
            expected_net = expected_net_value(retention_value, success_prob, action.default_cost)
            scored.append((expected_net, success_prob, action, candidate, result.applied))

        scored.sort(key=lambda row: (-row[0], -row[1], row[2].default_cost))

        pairs: list[tuple[Recommendation, ActionCatalog]] = []
        for rank, (expected_net, success_prob, action, _candidate, applied) in enumerate(
            scored[:TOP_N], start=1
        ):
            rationale = _rationale(
                rank, action.name, prediction.reason_codes, success_prob, expected_net
            )
            expected_value_saved = retention_value * Decimal(str(round(success_prob, 6)))
            recommendation = Recommendation(
                id=uuid4(),
                org_id=org_id,
                customer_id=prediction.customer_id,
                churn_prediction_id=prediction.id,
                action_id=action.id,
                rank=rank,
                rationale=rationale,
                reason_codes=list(prediction.reason_codes),
                success_probability=Decimal(str(round(success_prob, 5))),
                estimated_cost=action.default_cost,
                expected_value_saved=expected_value_saved.quantize(Decimal("0.01")),
                applied_rules=[a.to_dict() for a in applied],
                status=RecommendationStatus.PROPOSED,
                generated_at=now,
            )
            pairs.append((recommendation, action))
        return pairs


def _rule_defs(rules: Sequence[BusinessRule]) -> list[RuleDef]:
    return [
        RuleDef(
            id=rule.id,
            name=rule.name,
            priority=rule.priority,
            conditions=tuple(rule.conditions),
            effect=rule.effect,
            effect_params=rule.effect_params,
        )
        for rule in rules
    ]


def _rationale(
    rank: int, action_name: str, reason_codes: list[str], success_prob: float, expected_net: Decimal
) -> str:
    labels = (
        ", ".join(REASON_LABELS.get(code, code) for code in reason_codes) or "elevated churn risk"
    )
    return (
        f"#{rank}: {action_name} — addresses {labels}; historically succeeds "
        f"~{success_prob:.0%} of the time for similar customers "
        f"(estimated net value ${expected_net:,.2f})."
    )


def recommendation_to_dto(rec: Recommendation, action: ActionCatalog) -> RecommendationDTO:
    return RecommendationDTO(
        id=rec.id,
        customer_id=rec.customer_id,
        action_code=action.code,
        action_name=action.name,
        rank=rec.rank,
        rationale=rec.rationale,
        reason_codes=list(rec.reason_codes),
        success_probability=float(rec.success_probability),
        estimated_cost=float(rec.estimated_cost),
        expected_value_saved=float(rec.expected_value_saved),
        applied_rules=list(rec.applied_rules),
        status=rec.status,
        generated_at=rec.generated_at,
    )
