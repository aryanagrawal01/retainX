"""Pure churn-scoring helpers (ARCHITECTURE.md section 15.5).

Deterministic functions that turn a customer's stored feature snapshot into a
calibrated churn probability, a predicted class, and a risk band. No feature is
ever recomputed here — the snapshot is consumed as-is (FR-FE-03), and the model
artifact carries the exact feature order it was trained on.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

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

# A calibration bin needs at least this many holdout rows to be considered
# fully reliable evidence for a probability in that range (M9, section 15.5).
_MIN_RELIABLE_BIN_SAMPLES = 30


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


def calibration_bin_support(
    probability: float, calibration_bins: Sequence[Mapping[str, Any]]
) -> float:
    """How much holdout evidence backs this probability level: the sample
    count of the calibration bin ``probability`` falls in, as a fraction of
    :data:`_MIN_RELIABLE_BIN_SAMPLES` (capped at 1.0). ``calibration_bins`` is
    the model's stored ``metrics["calibration_bins"]`` from training."""
    for b in calibration_bins:
        lower, upper = float(b["lower"]), float(b["upper"])
        in_bin = lower <= probability <= upper if upper >= 1.0 else lower <= probability < upper
        if in_bin:
            return min(1.0, float(b["count"]) / _MIN_RELIABLE_BIN_SAMPLES)
    return 0.0


def compute_confidence(feature_completeness_: float, calibration_support: float) -> float:
    """Confidence = f(calibration-bin sample support, feature completeness)
    (section 15.5) — the simple average of the two signals, each already
    normalized to [0, 1]."""
    return round((feature_completeness_ + calibration_support) / 2.0, 5)
