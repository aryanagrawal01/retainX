"""Deterministic feature attribution: additive decomposition and determinism
(ARCHITECTURE.md section 15.5, FR-CP-04/FR-RCA-01)."""

from __future__ import annotations

import numpy as np
import pytest

from retainx.domain.enums import ModelAlgorithm
from retainx.ml import explain
from retainx.ml.calibration import PlattCalibrator
from retainx.ml.models import GradientBoostedTrees, LogisticRegression, StandardScaler
from retainx.ml.pipeline import TrainedChurnModel

_FEATURE_NAMES = ("f0", "f1", "f2")


def _dataset(seed: int = 0, n: int = 80) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.RandomState(seed)
    x = rng.randn(n, 3)
    logit = 1.5 * x[:, 0] - 1.0 * x[:, 1] + 0.3 * x[:, 2]
    y = (rng.rand(n) < 1.0 / (1.0 + np.exp(-logit))).astype(float)
    return x, y


def _linear_model() -> TrainedChurnModel:
    x, y = _dataset()
    scaler = StandardScaler().fit(x)
    estimator = LogisticRegression().fit(scaler.transform(x), y)
    calibrator = PlattCalibrator().fit(estimator.predict_proba(scaler.transform(x)), y)
    return TrainedChurnModel(
        scaler=scaler,
        estimator=estimator,
        calibrator=calibrator,
        feature_names=_FEATURE_NAMES,
        feature_set_version="fs_v1",
        algorithm=ModelAlgorithm.LOGISTIC_REGRESSION,
    )


def _tree_model() -> TrainedChurnModel:
    x, y = _dataset()
    scaler = StandardScaler().fit(x)
    estimator = GradientBoostedTrees(n_estimators=15, max_depth=3, random_state=1).fit(
        scaler.transform(x), y
    )
    calibrator = PlattCalibrator().fit(estimator.predict_proba(scaler.transform(x)), y)
    return TrainedChurnModel(
        scaler=scaler,
        estimator=estimator,
        calibrator=calibrator,
        feature_names=_FEATURE_NAMES,
        feature_set_version="fs_v1",
        algorithm=ModelAlgorithm.GRADIENT_BOOSTED_TREES,
    )


@pytest.mark.parametrize("build_model", [_linear_model, _tree_model])
def test_contributions_sum_to_decision_function(build_model) -> None:  # noqa: ANN001
    model = build_model()
    features = {"f0": 1.2, "f1": -0.4, "f2": 0.7}
    result = explain.explain(model, features)

    x_scaled = model.scaler.transform(np.asarray([[1.2, -0.4, 0.7]]))
    expected = float(model.estimator.decision_function(x_scaled)[0])
    actual = result.bias + sum(result.contributions.values())
    assert actual == pytest.approx(expected, abs=1e-6)


def test_linear_explanation_uses_exact_method() -> None:
    model = _linear_model()
    result = explain.explain(model, {"f0": 1.0, "f1": 0.0, "f2": 0.0})
    assert result.method == "linear_exact"


def test_tree_explanation_uses_saabas_method() -> None:
    model = _tree_model()
    result = explain.explain(model, {"f0": 1.0, "f1": 0.0, "f2": 0.0})
    assert result.method == "tree_saabas"


def test_explanation_is_deterministic() -> None:
    model = _tree_model()
    features = {"f0": 0.5, "f1": -1.1, "f2": 2.0}
    a = explain.explain(model, features)
    b = explain.explain(model, features)
    assert a.contributions == b.contributions
    assert a.bias == b.bias


def test_missing_feature_imputes_to_zero() -> None:
    model = _linear_model()
    result = explain.explain(model, {"f0": 1.0})  # f1, f2 missing
    assert set(result.contributions) == set(_FEATURE_NAMES)


def test_top_drivers_ranks_by_absolute_contribution() -> None:
    model = _linear_model()
    result = explain.explain(model, {"f0": 5.0, "f1": 0.01, "f2": -3.0})
    top = result.top_drivers(n=2)
    assert len(top) == 2
    magnitudes = [abs(v) for _, v in top]
    assert magnitudes == sorted(magnitudes, reverse=True)
    assert "f1" not in {name for name, _ in top}  # smallest contribution excluded
