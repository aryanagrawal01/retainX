"""CLV training pipeline: metric sanity and reproducibility (section 15.6)."""

from __future__ import annotations

import numpy as np

from retainx.features.clv.pipeline import train_clv_pipeline
from retainx.features.clv.training import ClvTrainingDataset
from retainx.ml.evaluation import r2_score


def _synthetic(n: int = 300, d: int = 6, seed: int = 0) -> ClvTrainingDataset:
    rng = np.random.RandomState(seed)
    x = rng.randn(n, d)
    # Revenue driven mostly by the first two features, plus noise; always positive.
    y = np.clip(500.0 + 300.0 * x[:, 0] - 150.0 * x[:, 1] + 50.0 * rng.randn(n), 0.0, None)
    return ClvTrainingDataset(
        x=x,
        y=y,
        snapshot_ids=tuple(str(i) for i in range(n)),
        order_keys=tuple(float(i) for i in range(n)),  # already time-ordered
        feature_names=tuple(f"f{i}" for i in range(d)),
    )


def test_pipeline_beats_the_mean_baseline() -> None:
    result = train_clv_pipeline(_synthetic(), seed=42)
    # A model that captured the linear signal should clearly beat R2 = 0
    # (the constant-mean baseline).
    assert result.metrics.r2 > 0.3
    assert result.n_train > result.n_validation


def test_pipeline_is_reproducible() -> None:
    dataset = _synthetic()
    a = train_clv_pipeline(dataset, seed=42)
    b = train_clv_pipeline(dataset, seed=42)
    assert a.metrics.rmse == b.metrics.rmse
    assert a.hyperparameters == b.hyperparameters
    x = dataset.x[:20]
    assert np.array_equal(a.model.predict_revenue(x), b.model.predict_revenue(x))


def test_r2_score_of_perfect_predictions_is_one() -> None:
    y = np.array([1.0, 2.0, 3.0, 4.0])
    assert r2_score(y, y) == 1.0


def test_r2_score_handles_zero_variance_target() -> None:
    y = np.array([5.0, 5.0, 5.0])
    pred = np.array([5.0, 4.0, 6.0])
    assert r2_score(y, y) == 0.0  # degenerate target -> defined as 0, never raises
    assert isinstance(r2_score(y, pred), float)
