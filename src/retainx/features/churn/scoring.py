"""Pure churn-scoring helpers (ARCHITECTURE.md section 15.5).

Deterministic functions that turn a customer's stored feature snapshot into a
calibrated churn probability, a predicted class, and a risk band. No feature is
ever recomputed here — the snapshot is consumed as-is (FR-FE-03), and the model
artifact carries the exact feature order it was trained on.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import numpy as np

from retainx.domain.enums import RiskBand
from retainx.features.churn.training import feature_row
from retainx.ml.pipeline import TrainedChurnModel

# Risk-band boundaries on the calibrated probability (section 15.5 defaults).
# Org-configurable thresholds are a later refinement.
RISK_THRESHOLDS: tuple[tuple[float, RiskBand], ...] = (
    (0.75, RiskBand.CRITICAL),
    (0.50, RiskBand.HIGH),
    (0.25, RiskBand.MEDIUM),
)
# Probability at or above which the predicted class is "will churn".
CHURN_THRESHOLD = 0.50


def risk_band(probability: float) -> RiskBand:
    """Map a calibrated probability to a risk band (ascending boundaries)."""
    for threshold, band in RISK_THRESHOLDS:
        if probability >= threshold:
            return band
    return RiskBand.LOW


def predicted_class(probability: float) -> bool:
    """Predicted churn class at the decision threshold."""
    return probability >= CHURN_THRESHOLD


def feature_completeness(features: Mapping[str, object], feature_names: Sequence[str]) -> float:
    """Fraction of the model's features that are present and non-null in the
    snapshot — a simple, honest data-quality signal stored with the prediction."""
    if not feature_names:
        return 0.0
    present = sum(1 for name in feature_names if features.get(name) is not None)
    return round(present / len(feature_names), 4)


def score_probability(model: TrainedChurnModel, features: Mapping[str, object]) -> float:
    """Calibrated churn probability for one customer's feature snapshot."""
    vector = feature_row(dict(features), model.feature_names)
    matrix = np.asarray([vector], dtype=float)
    return float(model.predict_proba(matrix)[0])
