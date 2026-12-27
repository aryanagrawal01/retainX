"""Churn model registry: list, readiness, train, promote.

Promotion deliberately does nothing clever: it calls the service and lets
``ModelQualityBelowFloorError`` propagate. The global handler turns that into a
422 carrying the class name, which the client renders as an explanation of why
the model cannot go to production.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from retainx.api.deps import CurrentContext, Facade, get_container
from retainx.app.container import Container
from retainx.core.exceptions import RetainXError
from retainx.domain.enums import ModelType
from retainx.features.churn.schemas import TrainRequest

router = APIRouter(prefix="/models", tags=["models"])

# Mirrors the service-layer floors in ChurnService.
MIN_ROWS = 500
MIN_POSITIVES = 50


class TrainBody(BaseModel):
    horizonDays: int = 90
    seed: int = 42


def _model_payload(model: Any) -> dict[str, Any]:
    hyper = model.hyperparameters or {}
    metrics = model.metrics
    return {
        "id": str(model.id),
        "version": model.version,
        "status": model.status.value,
        "algorithm": model.algorithm,
        "featureSetVersion": model.feature_set_version,
        "horizonDays": model.horizon_days or hyper.get("horizon_days") or 90,
        "trainedAt": model.trained_at.isoformat(),
        "trainedBy": str(model.trained_by) if model.trained_by else "—",
        "trainingRows": model.training_rows,
        "nTrain": int(hyper.get("n_train") or 0),
        "nValidation": int(hyper.get("n_validation") or 0),
        "nHoldout": int(hyper.get("n_holdout") or 0),
        "metrics": {
            "rocAuc": metrics.roc_auc,
            "prAuc": metrics.pr_auc,
            "precision": metrics.precision,
            "recall": metrics.recall,
            "f1": metrics.f1,
            "brier": metrics.brier,
            "accuracy": metrics.accuracy,
            "baseRate": metrics.base_rate,
            "precisionAtTopDecile": metrics.precision_at_top_decile,
            "calibrationMethod": metrics.calibration_method,
            "passedQualityGate": metrics.passed_quality_gate,
        },
        # Feature attribution and calibration bins are not persisted per model
        # today; the screen degrades to hiding those panels rather than showing
        # invented curves.
        "featureImportance": _feature_importance(hyper),
        "calibration": [],
    }


def _feature_importance(hyper: dict[str, Any]) -> list[dict[str, Any]]:
    raw = hyper.get("feature_importance") or hyper.get("importances")
    if not isinstance(raw, dict):
        return []
    ordered = sorted(raw.items(), key=lambda kv: abs(float(kv[1])), reverse=True)
    return [
        {"feature": name, "meanAbsContribution": abs(float(value))} for name, value in ordered[:8]
    ]


@router.get("")
def list_models(ctx: CurrentContext, facade: Facade) -> list[dict[str, Any]]:
    models = facade.list_models(ctx, ModelType.CHURN)
    return [_model_payload(m) for m in models]


@router.get("/training-readiness")
def readiness(ctx: CurrentContext, container: Container = Depends(get_container)) -> dict[str, Any]:
    """How much labelled history the org has, against the training floors."""
    from retainx.features.churn.training import build_dataset
    from retainx.features.feature_engineering.registry import FEATURE_SET_VERSION, feature_names
    from retainx.infrastructure.repositories import SqlTrainingDataRepository
    from retainx.ml.split import time_aware_split

    features_at = container.feature_service.latest_run_at(ctx)

    with container.unit_of_work() as uow:
        uow.bind_org(ctx.org_id)
        rows = SqlTrainingDataRepository(uow.session).load_training_rows(
            ctx.org_id, FEATURE_SET_VERSION
        )

    dataset = build_dataset(rows, feature_names(), 90, container.clock.now())
    holdout_positives = 0
    if dataset.n_rows:
        _, _, holdout_idx = time_aware_split(dataset.order_keys)
        holdout_positives = int(dataset.y[holdout_idx].sum())

    return {
        "labelledRows": dataset.n_rows,
        "positiveExamples": dataset.n_positives,
        "holdoutPositives": holdout_positives,
        "featuresComputedAt": features_at.isoformat() if features_at else None,
        "minRows": MIN_ROWS,
        "minPositives": MIN_POSITIVES,
        "ready": dataset.n_rows >= MIN_ROWS and dataset.n_positives >= MIN_POSITIVES,
    }


@router.post("/train")
def train(body: TrainBody, ctx: CurrentContext, facade: Facade) -> dict[str, Any]:
    model = facade.train_churn_model(
        ctx, TrainRequest(horizon_days=body.horizonDays, seed=body.seed)
    )
    return _model_payload(model)


@router.post("/{model_id}/promote")
def promote(model_id: UUID, ctx: CurrentContext, facade: Facade) -> dict[str, Any]:
    return _model_payload(facade.promote_model(ctx, model_id))


@router.post("/score-all")
def score_all(ctx: CurrentContext, facade: Facade) -> dict[str, Any]:
    run = facade.score_all_customers(ctx)
    return {
        "scoringRunId": str(run.scoring_run_id),
        "modelVersion": run.model_version,
        "totalCustomers": run.total_customers,
        "customersScored": run.customers_scored,
        "predictedAt": run.predicted_at.isoformat(),
    }


__all__ = ["router", "RetainXError"]
