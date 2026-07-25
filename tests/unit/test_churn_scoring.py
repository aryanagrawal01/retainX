"""Pure churn-scoring helpers: risk bands, class, completeness (section 15.5)."""

from __future__ import annotations

import numpy as np
import pytest

from retainx.domain.enums import ModelAlgorithm, RiskBand
from retainx.features.churn.scoring import (
    feature_completeness,
    predicted_class,
    risk_band,
    score_probability,
)
from retainx.ml.calibration import PlattCalibrator
from retainx.ml.models import LogisticRegression, StandardScaler
from retainx.ml.pipeline import TrainedChurnModel


@pytest.mark.parametrize(
    ("probability", "expected"),
    [
        (0.0, RiskBand.LOW),
        (0.24, RiskBand.LOW),
        (0.25, RiskBand.MEDIUM),
        (0.49, RiskBand.MEDIUM),
        (0.50, RiskBand.HIGH),
        (0.74, RiskBand.HIGH),
        (0.75, RiskBand.CRITICAL),
        (1.0, RiskBand.CRITICAL),
    ],
)
def test_risk_band_boundaries(probability: float, expected: RiskBand) -> None:
    assert risk_band(probability) is expected


def test_predicted_class_at_threshold() -> None:
    assert predicted_class(0.5) is True
    assert predicted_class(0.4999) is False


def test_feature_completeness() -> None:
    features = {"a": 1.0, "b": None, "c": 2.0}
    assert feature_completeness(features, ("a", "b", "c", "d")) == 0.5  # a, c present
    assert feature_completeness({}, ()) == 0.0


def _model() -> TrainedChurnModel:
    rng = np.random.RandomState(0)
    x = rng.randn(60, 2)
    y = (x[:, 0] > 0).astype(float)
    scaler = StandardScaler().fit(x)
    estimator = LogisticRegression().fit(scaler.transform(x), y)
    calibrator = PlattCalibrator().fit(estimator.predict_proba(scaler.transform(x)), y)
    return TrainedChurnModel(
        scaler=scaler,
        estimator=estimator,
        calibrator=calibrator,
        feature_names=("f0", "f1"),
        feature_set_version="fs_v1",
        algorithm=ModelAlgorithm.LOGISTIC_REGRESSION,
    )


def test_score_probability_uses_feature_order_and_imputes() -> None:
    model = _model()
    high = score_probability(model, {"f0": 3.0, "f1": 0.0})
    low = score_probability(model, {"f0": -3.0, "f1": 0.0})
    assert 0.0 <= low <= 1.0 and 0.0 <= high <= 1.0
    assert high > low  # f0 drives the positive class
    # A missing feature imputes to 0.0 rather than erroring.
    assert 0.0 <= score_probability(model, {"f0": 1.0}) <= 1.0


def test_score_probability_is_deterministic() -> None:
    model = _model()
    a = score_probability(model, {"f0": 1.2, "f1": -0.4})
    b = score_probability(model, {"f0": 1.2, "f1": -0.4})
    assert a == b
