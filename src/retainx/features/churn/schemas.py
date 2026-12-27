"""Churn training DTOs (the service-layer contract)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from retainx.domain.entities import ChurnPrediction, MlModel
from retainx.domain.enums import ModelStatus, ModelType, RiskBand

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


# --- Inference / scoring (M8) -----------------------------------------------


class ChurnPredictionDTO(BaseModel):
    """One customer's churn prediction (a self-describing, immutable record)."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    customer_id: UUID
    model_id: UUID
    model_version: int
    feature_set_version: str
    feature_snapshot_id: UUID
    scoring_run_id: UUID
    predicted_at: datetime
    probability: float
    predicted_churn: bool
    risk_band: RiskBand
    metadata: dict[str, Any]
    confidence: float
    shap_values: list[dict[str, Any]]
    reason_codes: list[str]

    @classmethod
    def from_entity(cls, prediction: ChurnPrediction) -> ChurnPredictionDTO:
        return cls(
            id=prediction.id,
            customer_id=prediction.customer_id,
            model_id=prediction.model_id,
            model_version=prediction.model_version,
            feature_set_version=prediction.feature_set_version,
            feature_snapshot_id=prediction.feature_snapshot_id,
            scoring_run_id=prediction.scoring_run_id,
            predicted_at=prediction.predicted_at,
            probability=float(prediction.probability),
            predicted_churn=prediction.predicted_churn,
            risk_band=prediction.risk_band,
            metadata=dict(prediction.prediction_metadata),
            confidence=float(prediction.confidence),
            shap_values=list(prediction.shap_values),
            reason_codes=list(prediction.reason_codes),
        )


class ScoringRunDTO(BaseModel):
    """Outcome of a batch scoring run."""

    model_config = ConfigDict(frozen=True)

    scoring_run_id: UUID
    model_id: UUID
    model_version: int
    feature_set_version: str
    predicted_at: datetime
    total_customers: int
    customers_scored: int
    skipped_incompatible: int
    skipped_unchanged: int


class ServingModelDTO(BaseModel):
    """The production model currently serving predictions."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    version: int
    algorithm: str
    feature_set_version: str
    trained_at: datetime
    roc_auc: float


class AtRiskCustomerDTO(BaseModel):
    """A high-risk customer for the dashboard queue."""

    model_config = ConfigDict(frozen=True)

    customer_id: UUID
    external_customer_id: str
    name: str
    probability: float
    risk_band: RiskBand
    predicted_at: datetime


class PredictionSummaryDTO(BaseModel):
    """Organization-level prediction dashboard (FR-DASH)."""

    model_config = ConfigDict(frozen=True)

    total_customers_scored: int
    by_band: dict[str, int]
    mean_probability: float
    high_risk_count: int
    at_risk: tuple[AtRiskCustomerDTO, ...]
    serving_model: ServingModelDTO | None
    last_run_at: datetime | None
