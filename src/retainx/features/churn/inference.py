"""ChurnScoringService: batch and per-customer churn inference (FR-CP-02).

Loads the current production model from the registry and scores customers
*exclusively* from their latest stored feature snapshots — features are never
recomputed here (FR-FE-03). Feature-set version compatibility is verified before
scoring. Predictions are append-only history (never overwritten). A batch run is
deterministic (the model is deterministic) and idempotent: re-running over the
same snapshots creates no new rows, while a newer snapshot triggers a re-score.

Kept separate from the training ``ChurnService`` (they have distinct concerns
and RBAC); the two together realize the architecture's ChurnService surface.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from retainx.core.auth_context import AuthContext
from retainx.core.authz import AccessGuard, Permission
from retainx.core.exceptions import (
    IncompatibleFeatureSetError,
    NoProductionModelError,
    NotFoundError,
)
from retainx.core.time import Clock
from retainx.domain.entities import ChurnPrediction, FeatureSnapshot, MlModel
from retainx.domain.enums import ModelType, RiskBand
from retainx.domain.interfaces.gateways import FileStore
from retainx.domain.interfaces.repositories import (
    ChurnPredictionRepository,
    CustomerRepository,
    FeatureSnapshotRepository,
    MetricEventRepository,
    MlModelRepository,
)
from retainx.domain.interfaces.uow import UnitOfWorkFactory
from retainx.features.audit.actions import AuditAction
from retainx.features.audit.service import AuditWriter
from retainx.features.churn.schemas import (
    AtRiskCustomerDTO,
    ChurnPredictionDTO,
    PredictionSummaryDTO,
    ScoringRunDTO,
    ServingModelDTO,
)
from retainx.features.churn.scoring import (
    CHURN_THRESHOLD,
    calibration_bin_support,
    compute_confidence,
    feature_completeness,
    predicted_class,
    risk_band,
    score_probability,
)
from retainx.features.metrics.names import MetricName
from retainx.features.metrics.service import MetricsWriter
from retainx.features.root_cause.taxonomy import map_reason_codes
from retainx.ml import explain
from retainx.ml.pipeline import TrainedChurnModel
from retainx.ml.registry import deserialize_model

MlModelRepoFactory = Callable[[Session], MlModelRepository]
PredictionRepoFactory = Callable[[Session], ChurnPredictionRepository]
SnapshotRepoFactory = Callable[[Session], FeatureSnapshotRepository]
CustomerRepoFactory = Callable[[Session], CustomerRepository]
MetricEventRepoFactory = Callable[[Session], MetricEventRepository]

_HISTORY_LIMIT = 50
_AT_RISK_LIMIT = 20


class ChurnScoringService:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        models: MlModelRepoFactory,
        predictions: PredictionRepoFactory,
        snapshots: SnapshotRepoFactory,
        customers: CustomerRepoFactory,
        file_store: FileStore,
        metric_events: MetricEventRepoFactory,
        metrics: MetricsWriter,
        audit: AuditWriter,
        guard: AccessGuard,
        clock: Clock,
    ) -> None:
        self._uow_factory = uow_factory
        self._models = models
        self._predictions = predictions
        self._snapshots = snapshots
        self._customers = customers
        self._file_store = file_store
        self._metric_events = metric_events
        self._metrics = metrics
        self._audit = audit
        self._guard = guard
        self._clock = clock

    # --- Scoring -------------------------------------------------------------

    def score_all(self, ctx: AuthContext) -> ScoringRunDTO:
        self._guard.require(ctx, Permission.PREDICTION_RUN)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            production = self._require_production(uow.session, ctx.org_id)
            trained = self._load_model(production)
            snapshots = self._snapshots(uow.session).latest_full_per_customer(ctx.org_id)
            predictions = self._predictions(uow.session)

            run_id = uuid4()
            now = self._clock.now()
            started = time.perf_counter()
            scored = incompatible = unchanged = 0
            for snapshot in snapshots:
                if snapshot.feature_set_version != production.feature_set_version:
                    incompatible += 1
                    continue
                latest = predictions.latest_for_customer(ctx.org_id, snapshot.customer_id)
                if (
                    latest is not None
                    and latest.model_id == production.id
                    and latest.feature_snapshot_id == snapshot.id
                ):
                    unchanged += 1  # already scored with this model + snapshot
                    continue
                predictions.add(
                    self._build_prediction(ctx.org_id, production, trained, snapshot, run_id, now)
                )
                scored += 1

            self._audit.record_in(
                uow.session,
                org_id=ctx.org_id,
                actor_id=ctx.user_id,
                action=AuditAction.PREDICTIONS_COMPUTED,
                detail={
                    "scoring_run_id": str(run_id),
                    "model_version": production.version,
                    "scored": scored,
                    "skipped_incompatible": incompatible,
                    "skipped_unchanged": unchanged,
                },
            )
            elapsed_ms = (time.perf_counter() - started) * 1000
            self._metrics.record_in(
                uow.session,
                self._metric_events,
                org_id=ctx.org_id,
                metric=MetricName.SCORING_RUN,
                value=Decimal(str(scored)),
                now=now,
            )
            self._metrics.record_in(
                uow.session,
                self._metric_events,
                org_id=ctx.org_id,
                metric=MetricName.PREDICTION_LATENCY_MS,
                value=Decimal(str(round(elapsed_ms, 2))),
                now=now,
            )
            dto = ScoringRunDTO(
                scoring_run_id=run_id,
                model_id=production.id,
                model_version=production.version,
                feature_set_version=production.feature_set_version,
                predicted_at=now,
                total_customers=len(snapshots),
                customers_scored=scored,
                skipped_incompatible=incompatible,
                skipped_unchanged=unchanged,
            )
            uow.commit()
            return dto

    def score_customer(self, ctx: AuthContext, customer_id: UUID) -> ChurnPredictionDTO:
        self._guard.require(ctx, Permission.PREDICTION_RUN)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            if self._customers(uow.session).get(ctx.org_id, customer_id) is None:
                raise NotFoundError("Customer", str(customer_id))
            production = self._require_production(uow.session, ctx.org_id)
            trained = self._load_model(production)
            snapshot = self._snapshots(uow.session).latest_for_customer(ctx.org_id, customer_id)
            if snapshot is None:
                raise NotFoundError("Feature snapshot", str(customer_id))
            if snapshot.feature_set_version != production.feature_set_version:
                raise IncompatibleFeatureSetError(
                    f"snapshot {snapshot.feature_set_version} != model "
                    f"{production.feature_set_version}"
                )
            prediction = self._build_prediction(
                ctx.org_id, production, trained, snapshot, uuid4(), self._clock.now()
            )
            self._predictions(uow.session).add(prediction)
            self._audit.record_in(
                uow.session,
                org_id=ctx.org_id,
                actor_id=ctx.user_id,
                action=AuditAction.PREDICTIONS_COMPUTED,
                entity_type="customer",
                entity_id=customer_id,
                detail={"model_version": production.version, "scored": 1},
            )
            dto = ChurnPredictionDTO.from_entity(prediction)
            uow.commit()
            return dto

    # --- Reads ---------------------------------------------------------------

    def get_latest_prediction(
        self, ctx: AuthContext, customer_id: UUID
    ) -> ChurnPredictionDTO | None:
        self._guard.require(ctx, Permission.PREDICTION_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            if self._customers(uow.session).get(ctx.org_id, customer_id) is None:
                raise NotFoundError("Customer", str(customer_id))
            latest = self._predictions(uow.session).latest_for_customer(ctx.org_id, customer_id)
            return ChurnPredictionDTO.from_entity(latest) if latest is not None else None

    def get_prediction_history(
        self, ctx: AuthContext, customer_id: UUID, limit: int = _HISTORY_LIMIT
    ) -> list[ChurnPredictionDTO]:
        self._guard.require(ctx, Permission.PREDICTION_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            if self._customers(uow.session).get(ctx.org_id, customer_id) is None:
                raise NotFoundError("Customer", str(customer_id))
            rows = self._predictions(uow.session).history_for_customer(
                ctx.org_id, customer_id, limit
            )
            return [ChurnPredictionDTO.from_entity(row) for row in rows]

    def get_summary(self, ctx: AuthContext) -> PredictionSummaryDTO:
        self._guard.require(ctx, Permission.PREDICTION_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            predictions_repo = self._predictions(uow.session)
            latest = predictions_repo.latest_per_customer(ctx.org_id)
            total = len(latest)

            by_band = {band.value: 0 for band in RiskBand}
            probability_sum = 0.0
            for prediction in latest:
                by_band[prediction.risk_band.value] += 1
                probability_sum += float(prediction.probability)
            mean_probability = round(probability_sum / total, 5) if total else 0.0
            high_risk_count = by_band[RiskBand.HIGH.value] + by_band[RiskBand.CRITICAL.value]

            customers = self._customers(uow.session)
            top = sorted(latest, key=lambda p: float(p.probability), reverse=True)[:_AT_RISK_LIMIT]
            at_risk: list[AtRiskCustomerDTO] = []
            for prediction in top:
                customer = customers.get(ctx.org_id, prediction.customer_id)
                at_risk.append(
                    AtRiskCustomerDTO(
                        customer_id=prediction.customer_id,
                        external_customer_id=(
                            customer.external_customer_id if customer is not None else "?"
                        ),
                        name=customer.name if customer is not None else "?",
                        probability=float(prediction.probability),
                        risk_band=prediction.risk_band,
                        predicted_at=prediction.predicted_at,
                    )
                )

            production = self._models(uow.session).get_production(ctx.org_id, ModelType.CHURN)
            serving = self._serving_dto(production) if production is not None else None
            return PredictionSummaryDTO(
                total_customers_scored=total,
                by_band=by_band,
                mean_probability=mean_probability,
                high_risk_count=high_risk_count,
                at_risk=tuple(at_risk),
                serving_model=serving,
                last_run_at=predictions_repo.latest_predicted_at(ctx.org_id),
            )

    # --- Internals -----------------------------------------------------------

    def _require_production(self, session: Session, org_id: UUID) -> MlModel:
        production = self._models(session).get_production(org_id, ModelType.CHURN)
        if production is None:
            raise NoProductionModelError("no production churn model to score with")
        return production

    def _load_model(self, model: MlModel) -> TrainedChurnModel:
        return deserialize_model(self._file_store.read(model.org_id, model.artifact_path))

    def _build_prediction(
        self,
        org_id: UUID,
        model: MlModel,
        trained: TrainedChurnModel,
        snapshot: FeatureSnapshot,
        run_id: UUID,
        now: datetime,
    ) -> ChurnPrediction:
        probability = score_probability(trained, snapshot.features)
        completeness = feature_completeness(snapshot.features, trained.feature_names)

        explanation = explain.explain(trained, snapshot.features)
        top_drivers = explanation.top_drivers()
        shap_values = [
            {
                "feature": feature,
                "value": snapshot.features.get(feature),
                "shap": round(contribution, 6),
            }
            for feature, contribution in top_drivers
        ]
        reason_codes = map_reason_codes(top_drivers)

        support = calibration_bin_support(probability, model.metrics.get("calibration_bins", ()))
        confidence = compute_confidence(completeness, support)

        return ChurnPrediction(
            id=uuid4(),
            org_id=org_id,
            customer_id=snapshot.customer_id,
            model_id=model.id,
            model_version=model.version,
            feature_set_version=model.feature_set_version,
            feature_snapshot_id=snapshot.id,
            scoring_run_id=run_id,
            predicted_at=now,
            probability=Decimal(str(round(probability, 5))),
            predicted_churn=predicted_class(probability),
            risk_band=risk_band(probability),
            prediction_metadata={
                "feature_completeness": completeness,
                "threshold": CHURN_THRESHOLD,
            },
            confidence=Decimal(str(confidence)),
            shap_values=shap_values,
            reason_codes=reason_codes,
        )

    @staticmethod
    def _serving_dto(model: MlModel) -> ServingModelDTO:
        return ServingModelDTO(
            id=model.id,
            version=model.version,
            algorithm=model.algorithm,
            feature_set_version=model.feature_set_version,
            trained_at=model.trained_at,
            roc_auc=float(model.metrics.get("roc_auc", 0.0)),
        )
