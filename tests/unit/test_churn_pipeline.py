"""Training pipeline: metric floor, calibration, and reproducibility (15.4)."""

from __future__ import annotations

import numpy as np
import pytest

from retainx.features.churn.training import TrainingDataset
from retainx.ml.pipeline import train_churn_pipeline
from retainx.ml.registry import passes_quality_gate


def _synthetic(n: int = 600, d: int = 8, seed: int = 0) -> TrainingDataset:
    rng = np.random.RandomState(seed)
    x = rng.randn(n, d)
    logit = 1.4 * x[:, 0] - 1.1 * x[:, 1] + 0.7 * x[:, 2] + 0.4 * rng.randn(n)
    y = (rng.rand(n) < 1.0 / (1.0 + np.exp(-logit))).astype(np.intp)
    return TrainingDataset(
        x=x,
        y=y,
        snapshot_ids=tuple(str(i) for i in range(n)),
        order_keys=tuple(float(i) for i in range(n)),  # already time-ordered
        feature_names=tuple(f"f{i}" for i in range(d)),
        horizon_days=90,
    )


def test_pipeline_meets_synthetic_auc_floor() -> None:
    result = train_churn_pipeline(_synthetic(), seed=42)
    # The ML regression bar for the seeded synthetic dataset (section 20).
    assert result.metrics.roc_auc >= 0.80
    assert result.n_train > result.n_validation
    assert result.calibration_method in {"isotonic", "platt"}


def test_pipeline_is_reproducible() -> None:
    dataset = _synthetic()
    a = train_churn_pipeline(dataset, seed=42)
    b = train_churn_pipeline(dataset, seed=42)
    # Same seed + data -> identical holdout metrics and the same chosen algorithm.
    assert a.metrics.roc_auc == b.metrics.roc_auc
    assert a.metrics.brier == b.metrics.brier
    assert a.algorithm == b.algorithm
    x = dataset.x[:25]
    assert np.array_equal(a.model.predict_proba(x), b.model.predict_proba(x))


def test_pipeline_evaluates_all_candidates() -> None:
    result = train_churn_pipeline(_synthetic(), seed=42)
    # Both the LogReg baseline and the GBT primary are searched.
    algos = {name.split("[")[0] for name in result.candidate_scores}
    assert "logistic_regression" in algos
    assert "gradient_boosted_trees" in algos


def test_pipeline_calibrated_probabilities_are_bounded() -> None:
    result = train_churn_pipeline(_synthetic(), seed=7)
    proba = result.model.predict_proba(_synthetic().x[:50])
    assert np.all((proba >= 0.0) & (proba <= 1.0))


def test_isotonic_used_when_validation_is_large() -> None:
    # >= 5000 rows -> validation fold >= 1000 -> isotonic calibration.
    result = train_churn_pipeline(_synthetic(n=5200), seed=42)
    assert result.calibration_method == "isotonic"


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_pipeline_trains_across_seeds(seed: int) -> None:
    result = train_churn_pipeline(_synthetic(seed=seed), seed=seed)
    assert 0.0 <= result.metrics.roc_auc <= 1.0
    assert passes_quality_gate(result.metrics) in (True, False)
