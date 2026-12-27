"""ChurnService: model training, promotion, and registry reads (FR-CP-01/05/07).

Milestone 7 scope is the *training* pipeline. ``train_model`` assembles the
as-of dataset from feature snapshots, runs the pipeline, persists the artifact
to org-partitioned storage, and registers the versioned model in ``staging``.
``promote_model`` is the explicit human action that moves a model to
``production`` (exactly one per type). No scoring/inference happens here.
"""

from __future__ import annotations

from collections.abc import Callable
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from retainx.core.auth_context import AuthContext
from retainx.core.authz import AccessGuard, Permission
from retainx.core.exceptions import (
    InsufficientDataError,
    ModelQualityBelowFloorError,
    NotFoundError,
)
from retainx.core.time import Clock
from retainx.domain.entities import MlModel
from retainx.domain.enums import ModelStatus, ModelType, NotificationType, Role
from retainx.domain.interfaces.gateways import FileStore
from retainx.domain.interfaces.repositories import (
    MlModelRepository,
    TrainingDataRepository,
    UserRepository,
)
from retainx.domain.interfaces.uow import UnitOfWorkFactory
from retainx.features.audit.actions import AuditAction
from retainx.features.audit.service import AuditWriter
from retainx.features.churn.schemas import ModelDTO, TrainRequest
from retainx.features.churn.training import build_dataset
from retainx.features.feature_engineering.registry import FEATURE_SET_VERSION, feature_names
from retainx.features.notifications.service import (
    NotificationRepoFactory,
    NotificationWriter,
    recipients_with_roles,
)
from retainx.ml.pipeline import train_churn_pipeline
from retainx.ml.registry import (
    passes_quality_gate,
    serialize_model,
    training_data_hash,
)

TrainingDataRepoFactory = Callable[[Session], TrainingDataRepository]
MlModelRepoFactory = Callable[[Session], MlModelRepository]
UserRepoFactory = Callable[[Session], UserRepository]

# Minimum viable training set (ARCHITECTURE.md section 15.4). Injectable so tests
# can exercise the pipeline on smaller synthetic datasets.
DEFAULT_MIN_ROWS = 500
DEFAULT_MIN_POSITIVES = 50
_ARTIFACT_CATEGORY = "models"
_RETRAIN_RECIPIENT_ROLES = (Role.ADMIN, Role.ANALYST)


class ChurnService:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        training_data: TrainingDataRepoFactory,
        models: MlModelRepoFactory,
        file_store: FileStore,
        users: UserRepoFactory,
        notifications: NotificationRepoFactory,
        notifier: NotificationWriter,
        audit: AuditWriter,
        guard: AccessGuard,
        clock: Clock,
        min_rows: int = DEFAULT_MIN_ROWS,
        min_positives: int = DEFAULT_MIN_POSITIVES,
    ) -> None:
        self._uow_factory = uow_factory
        self._training_data = training_data
        self._models = models
        self._file_store = file_store
        self._users = users
        self._notifications = notifications
        self._notifier = notifier
        self._audit = audit
        self._guard = guard
        self._clock = clock
        self._min_rows = min_rows
        self._min_positives = min_positives

    # --- Training ------------------------------------------------------------

    def train_model(self, ctx: AuthContext, req: TrainRequest) -> ModelDTO:
        self._guard.require(ctx, Permission.MODEL_TRAIN)
        horizon = req.validated_horizon()
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            rows = self._training_data(uow.session).load_training_rows(
                ctx.org_id, FEATURE_SET_VERSION
            )
            dataset = build_dataset(rows, feature_names(), horizon, self._clock.now())
            if dataset.n_rows < self._min_rows or dataset.n_positives < self._min_positives:
                raise InsufficientDataError(
                    f"need >= {self._min_rows} rows and >= {self._min_positives} positives; "
                    f"have {dataset.n_rows} rows, {dataset.n_positives} positives"
                )

            result = train_churn_pipeline(dataset, seed=req.seed)
            result.model.feature_set_version = FEATURE_SET_VERSION

            models_repo = self._models(uow.session)
            version = models_repo.next_version(ctx.org_id, ModelType.CHURN)
            artifact_path = self._file_store.save_bytes(
                ctx.org_id,
                _ARTIFACT_CATEGORY,
                f"churn_v{version}.joblib",
                serialize_model(result.model),
            )
            labels = [int(value) for value in dataset.y]
            data_hash = training_data_hash(
                list(zip(dataset.snapshot_ids, labels, strict=True)),
                horizon,
                FEATURE_SET_VERSION,
            )
            passed = passes_quality_gate(result.metrics)
            metrics = result.metrics.to_dict()
            metrics.update(
                calibration_method=result.calibration_method,
                validation_auc=round(result.validation_auc, 4),
                passed_quality_gate=passed,
            )
            hyperparameters = {
                **result.hyperparameters,
                "horizon_days": horizon,
                "candidate_scores": result.candidate_scores,
                "n_train": result.n_train,
                "n_validation": result.n_validation,
                "n_holdout": result.n_holdout,
            }
            model = MlModel(
                id=uuid4(),
                org_id=ctx.org_id,
                model_type=ModelType.CHURN,
                version=version,
                algorithm=result.algorithm.value,
                status=ModelStatus.STAGING,
                feature_set_version=FEATURE_SET_VERSION,
                hyperparameters=hyperparameters,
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
                action=AuditAction.MODEL_TRAINED,
                entity_type="ml_model",
                entity_id=model.id,
                detail={
                    "model_type": ModelType.CHURN.value,
                    "version": version,
                    "algorithm": result.algorithm.value,
                    "roc_auc": round(result.metrics.roc_auc, 4),
                    "passed_quality_gate": passed,
                    "horizon_days": horizon,
                },
            )
            for recipient_id in recipients_with_roles(
                self._users(uow.session), ctx.org_id, _RETRAIN_RECIPIENT_ROLES
            ):
                self._notifier.emit_in(
                    uow.session,
                    self._notifications,
                    org_id=ctx.org_id,
                    user_id=recipient_id,
                    notif_type=NotificationType.MODEL_RETRAINED,
                    title=f"Churn model v{version} trained",
                    body=(
                        f"ROC-AUC {result.metrics.roc_auc:.3f}; "
                        f"{'passed' if passed else 'did not pass'} the quality gate."
                    ),
                    link_entity_type="ml_model",
                    link_entity_id=model.id,
                )
            dto = ModelDTO.from_entity(model, is_production=False)
            uow.commit()
            return dto

    # --- Promotion -----------------------------------------------------------

    def promote_model(self, ctx: AuthContext, model_id: UUID) -> ModelDTO:
        self._guard.require(ctx, Permission.MODEL_PROMOTE)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            repo = self._models(uow.session)
            model = repo.get(ctx.org_id, model_id)
            if model is None:
                raise NotFoundError("Model", str(model_id))
            if model.status is not ModelStatus.PRODUCTION:
                if not model.metrics.get("passed_quality_gate", False):
                    raise ModelQualityBelowFloorError(
                        f"Model v{model.version} failed its evaluation quality gate "
                        "and cannot be promoted to production; it stays in staging."
                    )
                # Demote the incumbent first so the one-production index never
                # sees two production rows within the transaction.
                current = repo.get_production(ctx.org_id, model.model_type)
                if current is not None and current.id != model.id:
                    repo.update_status(ctx.org_id, current.id, ModelStatus.ARCHIVED)
                repo.update_status(ctx.org_id, model.id, ModelStatus.PRODUCTION)
                self._audit.record_in(
                    uow.session,
                    org_id=ctx.org_id,
                    actor_id=ctx.user_id,
                    action=AuditAction.MODEL_PROMOTED,
                    entity_type="ml_model",
                    entity_id=model.id,
                    detail={"model_type": model.model_type.value, "version": model.version},
                )
            dto = ModelDTO.from_entity(model, is_production=True)
            uow.commit()
            return dto

    # --- Reads ---------------------------------------------------------------

    def list_models(
        self, ctx: AuthContext, model_type: ModelType = ModelType.CHURN
    ) -> list[ModelDTO]:
        self._guard.require(ctx, Permission.MODEL_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            repo = self._models(uow.session)
            production = repo.get_production(ctx.org_id, model_type)
            production_id = production.id if production is not None else None
            return [
                ModelDTO.from_entity(model, is_production=model.id == production_id)
                for model in repo.list_by_type(ctx.org_id, model_type)
            ]

    def get_model(self, ctx: AuthContext, model_id: UUID) -> ModelDTO:
        self._guard.require(ctx, Permission.MODEL_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            repo = self._models(uow.session)
            model = repo.get(ctx.org_id, model_id)
            if model is None:
                raise NotFoundError("Model", str(model_id))
            production = repo.get_production(ctx.org_id, model.model_type)
            is_production = production is not None and production.id == model.id
            return ModelDTO.from_entity(model, is_production=is_production)
