"""CLV training pipeline: split -> train GB-regressor candidates -> evaluate
(ARCHITECTURE.md section 15.6).

The regression counterpart to ``features/churn/*/pipeline.py``: a time-aware
split, a small seeded hyperparameter search for
:class:`~retainx.ml.models.GradientBoostedRegressor` on the validation fold,
and a holdout evaluation. No calibration step — a regression target has no
probability to calibrate.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product
from typing import Any

import numpy as np
import numpy.typing as npt

from retainx.features.clv.training import ClvTrainingDataset
from retainx.ml.evaluation import RegressionReport, evaluate_regression, rmse
from retainx.ml.models import GradientBoostedRegressor, StandardScaler
from retainx.ml.split import time_aware_split

FloatArray = npt.NDArray[np.float64]

# Hyperparameter grid; a seeded subset is searched (mirrors the churn GBT grid).
_GBT_GRID: dict[str, tuple[Any, ...]] = {
    "n_estimators": (60, 120),
    "learning_rate": (0.05, 0.1, 0.2),
    "max_depth": (2, 3),
}
_SEARCH_SIZE = 4


@dataclass
class TrainedClvModel:
    """The reusable CLV inference artifact: preprocessing + regressor.

    Persisted to the file store and reloaded at prediction time, exactly like
    :class:`~retainx.ml.pipeline.TrainedChurnModel`.
    """

    scaler: StandardScaler
    estimator: GradientBoostedRegressor
    feature_names: tuple[str, ...]
    feature_set_version: str

    def predict_revenue(self, x_raw: FloatArray) -> FloatArray:
        return self.estimator.predict(self.scaler.transform(x_raw))


@dataclass(frozen=True)
class ClvPipelineResult:
    model: TrainedClvModel
    hyperparameters: dict[str, Any]
    metrics: RegressionReport
    validation_rmse: float
    n_train: int
    n_validation: int
    n_holdout: int


def _candidates(seed: int) -> list[dict[str, Any]]:
    keys = list(_GBT_GRID)
    combos = [dict(zip(keys, values, strict=True)) for values in product(*_GBT_GRID.values())]
    rng = np.random.RandomState(seed + 1)
    order = sorted(int(i) for i in rng.permutation(len(combos))[:_SEARCH_SIZE])
    return [combos[i] for i in order]


def train_clv_pipeline(dataset: ClvTrainingDataset, seed: int = 42) -> ClvPipelineResult:
    """Run the full CLV training protocol on an assembled dataset."""
    train_idx, val_idx, holdout_idx = time_aware_split(dataset.order_keys)

    scaler = StandardScaler().fit(dataset.x[train_idx])
    x_train = scaler.transform(dataset.x[train_idx])
    x_val = scaler.transform(dataset.x[val_idx])
    x_holdout = scaler.transform(dataset.x[holdout_idx])
    y_train, y_val, y_holdout = dataset.y[train_idx], dataset.y[val_idx], dataset.y[holdout_idx]

    best_params: dict[str, Any] | None = None
    best_estimator: GradientBoostedRegressor | None = None
    best_val_rmse = float("inf")
    for params in _candidates(seed):
        estimator = GradientBoostedRegressor(random_state=seed, **params).fit(x_train, y_train)
        val_rmse = rmse(y_val, estimator.predict(x_val))
        if val_rmse < best_val_rmse:
            best_val_rmse = val_rmse
            best_params = {**params, "seed": seed}
            best_estimator = estimator

    assert best_estimator is not None and best_params is not None
    metrics = evaluate_regression(y_holdout, best_estimator.predict(x_holdout))
    model = TrainedClvModel(
        scaler=scaler,
        estimator=best_estimator,
        feature_names=dataset.feature_names,
        feature_set_version="",  # set by the caller from the registry constant
    )
    return ClvPipelineResult(
        model=model,
        hyperparameters=best_params,
        metrics=metrics,
        validation_rmse=round(best_val_rmse, 4),
        n_train=int(train_idx.shape[0]),
        n_validation=int(val_idx.shape[0]),
        n_holdout=int(holdout_idx.shape[0]),
    )
