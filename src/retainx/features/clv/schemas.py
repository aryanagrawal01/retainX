"""CLV DTOs (the service-layer contract)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from retainx.domain.entities import ClvPrediction, MlModel
from retainx.domain.enums import ModelStatus


class ClvTrainRequest(BaseModel):
    """Parameters for a CLV training run. No horizon: the target window is
    the fixed 365-day forward revenue (ARCHITECTURE.md section 15.6)."""

    model_config = ConfigDict(frozen=True)

    seed: int = Field(default=42)


class ClvModelMetricsDTO(BaseModel):
    """Regression evaluation metrics — CLV's counterpart to churn's
    ``ModelMetricsDTO`` (a continuous target has no AUC/precision/recall)."""

    model_config = ConfigDict(frozen=True)

    rmse: float
    mae: float
    r2: float
    mean_actual: float
    mean_predicted: float
    n_holdout: int

    @classmethod
    def from_metrics(cls, metrics: dict[str, Any]) -> ClvModelMetricsDTO:
        return cls(
            rmse=float(metrics.get("rmse", 0.0)),
            mae=float(metrics.get("mae", 0.0)),
            r2=float(metrics.get("r2", 0.0)),
            mean_actual=float(metrics.get("mean_actual", 0.0)),
            mean_predicted=float(metrics.get("mean_predicted", 0.0)),
            n_holdout=int(metrics.get("n_holdout", 0)),
        )


class ClvModelDTO(BaseModel):
    """A registered CLV model version (metadata + regression metrics)."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    version: int
    algorithm: str
    status: ModelStatus
    feature_set_version: str
    training_rows: int
    training_data_hash: str
    trained_by: UUID | None
    trained_at: datetime
    is_production: bool
    metrics: ClvModelMetricsDTO

    @classmethod
    def from_entity(cls, model: MlModel, *, is_production: bool) -> ClvModelDTO:
        return cls(
            id=model.id,
            version=model.version,
            algorithm=model.algorithm,
            status=model.status,
            feature_set_version=model.feature_set_version,
            training_rows=model.training_rows,
            training_data_hash=model.training_data_hash,
            trained_by=model.trained_by,
            trained_at=model.trained_at,
            is_production=is_production,
            metrics=ClvModelMetricsDTO.from_metrics(model.metrics),
        )


class ClvPredictionDTO(BaseModel):
    """One customer's CLV estimate (a self-describing, immutable record)."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    customer_id: UUID
    model_id: UUID | None
    predicted_at: datetime
    expected_revenue_12m: float
    expected_revenue_24m: float
    expected_profit_12m: float
    expected_lifespan_months: float
    retention_value: float
    method: str

    @classmethod
    def from_entity(cls, prediction: ClvPrediction) -> ClvPredictionDTO:
        return cls(
            id=prediction.id,
            customer_id=prediction.customer_id,
            model_id=prediction.model_id,
            predicted_at=prediction.predicted_at,
            expected_revenue_12m=float(prediction.expected_revenue_12m),
            expected_revenue_24m=float(prediction.expected_revenue_24m),
            expected_profit_12m=float(prediction.expected_profit_12m),
            expected_lifespan_months=float(prediction.expected_lifespan_months),
            retention_value=float(prediction.retention_value),
            method=prediction.method,
        )


class ClvRankingDTO(BaseModel):
    """A customer ranked by retention value, for the top-N ranking view."""

    model_config = ConfigDict(frozen=True)

    customer_id: UUID
    external_customer_id: str
    name: str
    retention_value: float
    expected_revenue_12m: float
    method: str


class ClvRunResultDTO(BaseModel):
    """Outcome of a batch CLV prediction run."""

    model_config = ConfigDict(frozen=True)

    predicted_at: datetime
    total_customers: int
    customers_scored: int
    scored_with_model: int
    scored_with_heuristic: int
