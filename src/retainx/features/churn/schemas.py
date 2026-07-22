"""Churn training DTOs (the service-layer contract)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from retainx.domain.entities import MlModel
from retainx.domain.enums import ModelStatus, ModelType

# Prediction horizons the platform supports (ARCHITECTURE.md section 15.4).
SUPPORTED_HORIZONS = (30, 60, 90)


class TrainRequest(BaseModel):
    """Parameters for a churn training run."""

    model_config = ConfigDict(frozen=True)

    horizon_days: int = Field(default=90)
    seed: int = Field(default=42)

    def validated_horizon(self) -> int:
        if self.horizon_days not in SUPPORTED_HORIZONS:
            raise ValueError(f"horizon_days must be one of {SUPPORTED_HORIZONS}")
        return self.horizon_days


class ModelMetricsDTO(BaseModel):
    """Headline evaluation metrics, surfaced for the registry UI."""

    model_config = ConfigDict(frozen=True)

    roc_auc: float
    pr_auc: float
    brier: float
    accuracy: float
    precision: float
    recall: float
    f1: float
    base_rate: float
    precision_at_top_decile: float
    calibration_method: str
    passed_quality_gate: bool

    @classmethod
    def from_metrics(cls, metrics: dict[str, Any]) -> ModelMetricsDTO:
        return cls(
            roc_auc=float(metrics.get("roc_auc", 0.0)),
            pr_auc=float(metrics.get("pr_auc", 0.0)),
            brier=float(metrics.get("brier", 0.0)),
            accuracy=float(metrics.get("accuracy", 0.0)),
            precision=float(metrics.get("precision", 0.0)),
            recall=float(metrics.get("recall", 0.0)),
            f1=float(metrics.get("f1", 0.0)),
            base_rate=float(metrics.get("base_rate", 0.0)),
            precision_at_top_decile=float(metrics.get("precision_at_top_decile", 0.0)),
            calibration_method=str(metrics.get("calibration_method", "")),
            passed_quality_gate=bool(metrics.get("passed_quality_gate", False)),
        )


class ModelDTO(BaseModel):
    """A registered model version (metadata + metrics; never the artifact)."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    model_type: ModelType
    version: int
    algorithm: str
    status: ModelStatus
    feature_set_version: str
    horizon_days: int | None
    training_rows: int
    training_data_hash: str
    trained_by: UUID | None
    trained_at: datetime
    is_production: bool
    metrics: ModelMetricsDTO
    hyperparameters: dict[str, Any]

    @classmethod
    def from_entity(cls, model: MlModel, *, is_production: bool) -> ModelDTO:
        horizon = model.hyperparameters.get("horizon_days")
        return cls(
            id=model.id,
            model_type=model.model_type,
            version=model.version,
            algorithm=model.algorithm,
            status=model.status,
            feature_set_version=model.feature_set_version,
            horizon_days=int(horizon) if horizon is not None else None,
            training_rows=model.training_rows,
            training_data_hash=model.training_data_hash,
            trained_by=model.trained_by,
            trained_at=model.trained_at,
            is_production=is_production,
            metrics=ModelMetricsDTO.from_metrics(model.metrics),
            hyperparameters=dict(model.hyperparameters),
        )
