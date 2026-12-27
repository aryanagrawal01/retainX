"""ClvService: CLV model training/promotion/registry, plus batch and
per-customer CLV prediction with a heuristic cold-start fallback (FR-CLV).

Mirrors the churn milestones' split (ADR-0009): training/registry methods
parallel ``ChurnService``, and prediction methods parallel
``ChurnScoringService`` — except CLV never raises for a missing/incompatible
production model, it falls back to the always-available heuristic
(ARCHITECTURE.md section 15.6). CLV scoring reads each customer's *latest
churn prediction* for its churn-probability input; customers with no churn
prediction yet are skipped (counted, not silently guessed at).
"""

from __future__ import annotations

from collections.abc import Callable
from uuid import UUID, uuid4

import numpy as np
import numpy.typing as npt
from sqlalchemy.orm import Session

from retainx.core.auth_context import AuthContext
from retainx.core.authz import AccessGuard, Permission
from retainx.core.exceptions import InsufficientDataError, NotFoundError
from retainx.core.time import Clock
from retainx.domain.entities import ClvPrediction, MlModel
from retainx.domain.enums import ModelStatus, ModelType
from retainx.domain.interfaces.gateways import FileStore
from retainx.domain.interfaces.repositories import (
    ChurnPredictionRepository,
    ClvPredictionRepository,
    ClvTrainingDataRepository,
    CustomerRepository,
    FeatureSnapshotRepository,
    MlModelRepository,
)
from retainx.domain.interfaces.uow import UnitOfWorkFactory
from retainx.features.audit.actions import AuditAction
from retainx.features.audit.service import AuditWriter
from retainx.features.churn.training import feature_row
from retainx.features.clv.heuristic import heuristic_clv, model_clv
from retainx.features.clv.pipeline import TrainedClvModel, train_clv_pipeline
from retainx.features.clv.schemas import (
    ClvModelDTO,
    ClvPredictionDTO,
    ClvRankingDTO,
    ClvRunResultDTO,
    ClvTrainRequest,
)
from retainx.features.clv.training import build_clv_dataset
from retainx.features.feature_engineering.registry import FEATURE_SET_VERSION, feature_names
from retainx.ml.registry import clv_training_data_hash, deserialize_clv_model, serialize_clv_model

FloatArray = npt.NDArray[np.float64]

MlModelRepoFactory = Callable[[Session], MlModelRepository]
ClvTrainingDataRepoFactory = Callable[[Session], ClvTrainingDataRepository]
ClvPredictionRepoFactory = Callable[[Session], ClvPredictionRepository]
ChurnPredictionRepoFactory = Callable[[Session], ChurnPredictionRepository]
SnapshotRepoFactory = Callable[[Session], FeatureSnapshotRepository]
CustomerRepoFactory = Callable[[Session], CustomerRepository]

DEFAULT_MIN_ROWS = 200
_ARTIFACT_CATEGORY = "models"
_DEFAULT_HORIZON_DAYS = 90
_TOP_RANKING_LIMIT = 20


class ClvService:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        training_data: ClvTrainingDataRepoFactory,
        models: MlModelRepoFactory,
        predictions: ClvPredictionRepoFactory,
        churn_predictions: ChurnPredictionRepoFactory,
        snapshots: SnapshotRepoFactory,
        customers: CustomerRepoFactory,
        file_store: FileStore,
        audit: AuditWriter,
        guard: AccessGuard,
        clock: Clock,
        min_rows: int = DEFAULT_MIN_ROWS,
    ) -> None:
        self._uow_factory = uow_factory
        self._training_data = training_data
        self._models = models
        self._predictions = predictions
        self._churn_predictions = churn_predictions
        self._snapshots = snapshots
        self._customers = customers
        self._file_store = file_store
        self._audit = audit
        self._guard = guard
        self._clock = clock
        self._min_rows = min_rows

    # --- Training / registry (mirrors ChurnService) --------------------------

    def train_model(self, ctx: AuthContext, req: ClvTrainRequest) -> ClvModelDTO:
        self._guard.require(ctx, Permission.CLV_RUN)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            rows = self._training_data(uow.session).load_training_rows(
                ctx.org_id, FEATURE_SET_VERSION
            )
            dataset = build_clv_dataset(rows, feature_names(), self._clock.now())
            if dataset.n_rows < self._min_rows:
                raise InsufficientDataError(
                    f"need >= {self._min_rows} rows with a fully elapsed revenue "
                    f"window; have {dataset.n_rows} rows"
                )

            result = train_clv_pipeline(dataset, seed=req.seed)
            result.model.feature_set_version = FEATURE_SET_VERSION

            models_repo = self._models(uow.session)
            version = models_repo.next_version(ctx.org_id, ModelType.CLV)
            artifact_path = self._file_store.save_bytes(
                ctx.org_id,
                _ARTIFACT_CATEGORY,
                f"clv_v{version}.joblib",
                serialize_clv_model(result.model),
            )
            data_hash = clv_training_data_hash(
                list(zip(dataset.snapshot_ids, (float(v) for v in dataset.y), strict=True)),
                FEATURE_SET_VERSION,
            )
            metrics = result.metrics.to_dict()
            metrics.update(validation_rmse=result.validation_rmse, passed_quality_gate=True)
            model = MlModel(
                id=uuid4(),
                org_id=ctx.org_id,
                model_type=ModelType.CLV,
                version=version,
                algorithm="gradient_boosted_regressor",
                status=ModelStatus.STAGING,
                feature_set_version=FEATURE_SET_VERSION,
                hyperparameters={
                    **result.hyperparameters,
                    "n_train": result.n_train,
                    "n_validation": result.n_validation,
                    "n_holdout": result.n_holdout,
                },
                metrics=metrics,
                training_rows=dataset.n_rows,
                training_data_hash=data_hash,
                artifact_path=artifact_path,
                trained_by=ctx.user_id,
                trained_at=self._clock.now(),
            )
            models_repo.add(model)
            self._audit.record_in(
                uow.session,
                org_id=ctx.org_id,
                actor_id=ctx.user_id,
                action=AuditAction.CLV_COMPUTED,
                entity_type="ml_model",
                entity_id=model.id,
                detail={
                    "model_type": ModelType.CLV.value,
                    "version": version,
                    "rmse": round(result.metrics.rmse, 4),
                    "r2": round(result.metrics.r2, 4),
                },
            )
            dto = ClvModelDTO.from_entity(model, is_production=False)
            uow.commit()
            return dto

    def promote_model(self, ctx: AuthContext, model_id: UUID) -> ClvModelDTO:
        self._guard.require(ctx, Permission.CLV_RUN)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            repo = self._models(uow.session)
            model = repo.get(ctx.org_id, model_id)
            if model is None:
                raise NotFoundError("Model", str(model_id))
            if model.status is not ModelStatus.PRODUCTION:
                current = repo.get_production(ctx.org_id, model.model_type)
                if current is not None and current.id != model.id:
                    repo.update_status(ctx.org_id, current.id, ModelStatus.ARCHIVED)
                repo.update_status(ctx.org_id, model.id, ModelStatus.PRODUCTION)
                self._audit.record_in(
                    uow.session,
                    org_id=ctx.org_id,
                    actor_id=ctx.user_id,
                    action=AuditAction.CLV_COMPUTED,
                    entity_type="ml_model",
                    entity_id=model.id,
                    detail={"model_type": model.model_type.value, "promoted": True},
                )
            dto = ClvModelDTO.from_entity(model, is_production=True)
            uow.commit()
            return dto

    def list_models(self, ctx: AuthContext) -> list[ClvModelDTO]:
        self._guard.require(ctx, Permission.CLV_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            repo = self._models(uow.session)
            production = repo.get_production(ctx.org_id, ModelType.CLV)
            production_id = production.id if production is not None else None
            return [
                ClvModelDTO.from_entity(model, is_production=model.id == production_id)
                for model in repo.list_by_type(ctx.org_id, ModelType.CLV)
            ]

    # --- Prediction ------------------------------------------------------------

    def predict_all(self, ctx: AuthContext) -> ClvRunResultDTO:
        self._guard.require(ctx, Permission.CLV_RUN)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            production = self._models(uow.session).get_production(ctx.org_id, ModelType.CLV)
            trained = self._load_model(production) if production is not None else None
            snapshots = self._snapshots(uow.session).latest_full_per_customer(ctx.org_id)
            customers = self._customers(uow.session)
            churn_repo = self._churn_predictions(uow.session)
            models_repo = self._models(uow.session)
            predictions = self._predictions(uow.session)

            now = self._clock.now()
            scored_model = scored_heuristic = 0
            for snapshot in snapshots:
                customer = customers.get(ctx.org_id, snapshot.customer_id)
                churn = churn_repo.latest_for_customer(ctx.org_id, snapshot.customer_id)
                if customer is None or churn is None:
                    continue  # needs a churn prediction to compute retention_value

                horizon_days = self._horizon_for(models_repo, ctx.org_id, churn.model_id)
                use_model = (
                    production is not None
                    and trained is not None
                    and snapshot.feature_set_version == production.feature_set_version
                )
                if use_model:
                    assert production is not None and trained is not None
                    x_row = _feature_matrix(snapshot.features, trained.feature_names)
                    predicted = float(trained.predict_revenue(x_row)[0])
                    components = model_clv(predicted, float(churn.probability), horizon_days)
                    model_id = production.id
                    scored_model += 1
                else:
                    components = heuristic_clv(customer.mrr, float(churn.probability), horizon_days)
                    model_id = None
                    scored_heuristic += 1

                predictions.add(
                    ClvPrediction(
                        id=uuid4(),
                        org_id=ctx.org_id,
                        customer_id=snapshot.customer_id,
                        model_id=model_id,
                        predicted_at=now,
                        expected_revenue_12m=components.expected_revenue_12m,
                        expected_revenue_24m=components.expected_revenue_24m,
                        expected_profit_12m=components.expected_profit_12m,
                        expected_lifespan_months=components.expected_lifespan_months,
                        retention_value=components.retention_value,
                        method=components.method,
                    )
                )

            total_scored = scored_model + scored_heuristic
            self._audit.record_in(
                uow.session,
                org_id=ctx.org_id,
                actor_id=ctx.user_id,
                action=AuditAction.CLV_COMPUTED,
                detail={
                    "customers_scored": total_scored,
                    "scored_with_model": scored_model,
                    "scored_with_heuristic": scored_heuristic,
                },
            )
            dto = ClvRunResultDTO(
                predicted_at=now,
                total_customers=len(snapshots),
                customers_scored=total_scored,
                scored_with_model=scored_model,
                scored_with_heuristic=scored_heuristic,
            )
            uow.commit()
            return dto

    def get_clv(self, ctx: AuthContext, customer_id: UUID) -> ClvPredictionDTO | None:
        self._guard.require(ctx, Permission.CLV_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            if self._customers(uow.session).get(ctx.org_id, customer_id) is None:
                raise NotFoundError("Customer", str(customer_id))
            latest = self._predictions(uow.session).latest_for_customer(ctx.org_id, customer_id)
            return ClvPredictionDTO.from_entity(latest) if latest is not None else None

    def get_top_by_retention_value(
        self, ctx: AuthContext, limit: int = _TOP_RANKING_LIMIT
    ) -> list[ClvRankingDTO]:
        self._guard.require(ctx, Permission.CLV_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            top = self._predictions(uow.session).top_by_retention_value(ctx.org_id, limit)
            customers = self._customers(uow.session)
            rankings: list[ClvRankingDTO] = []
            for prediction in top:
                customer = customers.get(ctx.org_id, prediction.customer_id)
                rankings.append(
                    ClvRankingDTO(
                        customer_id=prediction.customer_id,
                        external_customer_id=(
                            customer.external_customer_id if customer is not None else "?"
                        ),
                        name=customer.name if customer is not None else "?",
                        retention_value=float(prediction.retention_value),
                        expected_revenue_12m=float(prediction.expected_revenue_12m),
                        method=prediction.method,
                    )
                )
            return rankings

    # --- Internals ---------------------------------------------------------

    def _load_model(self, model: MlModel) -> TrainedClvModel:
        return deserialize_clv_model(self._file_store.read(model.org_id, model.artifact_path))

    @staticmethod
    def _horizon_for(models_repo: MlModelRepository, org_id: UUID, model_id: UUID) -> int:
        churn_model = models_repo.get(org_id, model_id)
        if churn_model is None:
            return _DEFAULT_HORIZON_DAYS
        horizon = churn_model.hyperparameters.get("horizon_days")
        return int(horizon) if horizon is not None else _DEFAULT_HORIZON_DAYS


def _feature_matrix(features: dict[str, object], names: tuple[str, ...]) -> FloatArray:
    vector = feature_row(features, names)
    return np.asarray([vector], dtype=float)
