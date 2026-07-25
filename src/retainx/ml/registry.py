"""Model-registry helpers: reproducibility hashing, artifact (de)serialization,
and the evaluation quality gate (ARCHITECTURE.md sections 15.4 and 15.7).

These are pure functions and IO helpers; the database side of the registry is
the ``MlModelRepository``, and orchestration lives in the churn service.
"""

from __future__ import annotations

import hashlib
import io
from collections.abc import Sequence

import joblib

from retainx.features.clv.pipeline import TrainedClvModel
from retainx.ml.evaluation import EvaluationReport
from retainx.ml.pipeline import TrainedChurnModel

# Quality gate (section 15.4 step 6): the model must discriminate and be better
# calibrated than the trivial base-rate predictor, else it stays in staging.
QUALITY_GATE_AUC = 0.65


def training_data_hash(
    labeled_rows: Sequence[tuple[str, int]], horizon_days: int, feature_set_version: str
) -> str:
    """SHA-256 identity of exactly what a model saw: the sorted (snapshot id,
    label) pairs plus the horizon and feature-set version. Two runs over the
    same data produce the same hash, enabling exact audit and reproducibility
    checks (section 15.7)."""
    parts = [f"{snapshot_id}:{label}" for snapshot_id, label in sorted(labeled_rows)]
    payload = "|".join([feature_set_version, f"h{horizon_days}", *parts])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def clv_training_data_hash(
    labeled_rows: Sequence[tuple[str, float]], feature_set_version: str
) -> str:
    """CLV's counterpart to :func:`training_data_hash` — a continuous revenue
    label rather than a binary churn label, no label-window horizon (the CLV
    target window is the fixed 365-day forward revenue, section 15.6)."""
    parts = [f"{snapshot_id}:{label:.2f}" for snapshot_id, label in sorted(labeled_rows)]
    payload = "|".join([feature_set_version, *parts])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def serialize_model(model: TrainedChurnModel) -> bytes:
    """Serialize a fitted pipeline to bytes via joblib (section 15.4 step 7)."""
    buffer = io.BytesIO()
    joblib.dump(model, buffer)
    return buffer.getvalue()


def deserialize_model(data: bytes) -> TrainedChurnModel:
    """Reload a fitted pipeline previously produced by :func:`serialize_model`."""
    model = joblib.load(io.BytesIO(data))
    if not isinstance(model, TrainedChurnModel):  # defensive: never trust bytes blindly
        raise TypeError(f"artifact is not a TrainedChurnModel: {type(model)!r}")
    return model


def serialize_clv_model(model: TrainedClvModel) -> bytes:
    """Serialize a fitted CLV pipeline to bytes via joblib."""
    buffer = io.BytesIO()
    joblib.dump(model, buffer)
    return buffer.getvalue()


def deserialize_clv_model(data: bytes) -> TrainedClvModel:
    """Reload a fitted CLV pipeline previously produced by
    :func:`serialize_clv_model`."""
    model = joblib.load(io.BytesIO(data))
    if not isinstance(model, TrainedClvModel):  # defensive: never trust bytes blindly
        raise TypeError(f"artifact is not a TrainedClvModel: {type(model)!r}")
    return model


def base_rate_brier(base_rate: float) -> float:
    """Brier score of the constant base-rate predictor — the bar calibration
    must beat."""
    return base_rate * (1.0 - base_rate)


def passes_quality_gate(metrics: EvaluationReport) -> bool:
    """AUC at or above the floor *and* Brier better than the base-rate baseline."""
    return metrics.roc_auc >= QUALITY_GATE_AUC and metrics.brier < base_rate_brier(
        metrics.base_rate
    )
