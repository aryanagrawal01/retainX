"""Churn training pipeline: split -> train candidates -> calibrate -> evaluate.

Implements ARCHITECTURE.md section 15.4 with RetainX's numpy estimators
(ADR-0008): a time-aware split, a Logistic Regression baseline plus a
gradient-boosted-trees primary with a small seeded hyperparameter search on the
validation fold, calibration of the best candidate, and a holdout evaluation.

The whole procedure is deterministic for a fixed seed and dataset, so a model is
exactly reproducible — the property the reproducibility tests pin.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import product
from typing import Any

import numpy as np
import numpy.typing as npt

from retainx.domain.enums import ModelAlgorithm
from retainx.features.churn.training import TrainingDataset
from retainx.ml.calibration import Calibrator, fit_calibrator
from retainx.ml.evaluation import EvaluationReport, evaluate, roc_auc
from retainx.ml.models import (
    GradientBoostedTrees,
    LogisticRegression,
    StandardScaler,
)
from retainx.ml.split import time_aware_split

FloatArray = npt.NDArray[np.float64]
IntArray = npt.NDArray[np.intp]

Estimator = LogisticRegression | GradientBoostedTrees

# Baseline hyperparameter grid (L2 strength).
_LR_L2_GRID: tuple[float, ...] = (0.5, 1.0, 2.0)
# Primary (GBT) hyperparameter grid; a seeded subset is searched.
_GBT_GRID: dict[str, tuple[Any, ...]] = {
    "n_estimators": (60, 120),
    "learning_rate": (0.05, 0.1, 0.2),
    "max_depth": (2, 3),
}
_GBT_SEARCH_SIZE = 4
_LR_SEARCH_SIZE = 2


@dataclass
class TrainedChurnModel:
    """The reusable inference artifact: preprocessing + estimator + calibrator.

    Persisted to the file store and reloaded at scoring time (M8). Holds only
    picklable numpy state.
    """

    scaler: StandardScaler
    estimator: Estimator
    calibrator: Calibrator
    feature_names: tuple[str, ...]
    feature_set_version: str
    algorithm: ModelAlgorithm

    def predict_proba(self, x_raw: FloatArray) -> FloatArray:
        raw = self.estimator.predict_proba(self.scaler.transform(x_raw))
        return self.calibrator.transform(raw)


@dataclass(frozen=True)
class PipelineResult:
    model: TrainedChurnModel
    algorithm: ModelAlgorithm
    hyperparameters: dict[str, Any]
    calibration_method: str
    metrics: EvaluationReport
    validation_auc: float
    n_train: int
    n_validation: int
    n_holdout: int
    candidate_scores: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class _Candidate:
    estimator: Estimator
    algorithm: ModelAlgorithm
    hyperparameters: dict[str, Any]
    validation_auc: float


def _lr_candidates(seed: int) -> list[dict[str, Any]]:
    rng = np.random.RandomState(seed)
    size = min(_LR_SEARCH_SIZE, len(_LR_L2_GRID))
    chosen = sorted(int(i) for i in rng.choice(len(_LR_L2_GRID), size=size, replace=False))
    return [{"l2": float(_LR_L2_GRID[i])} for i in chosen]


def _gbt_candidates(seed: int) -> list[dict[str, Any]]:
    keys = list(_GBT_GRID)
    combos = [dict(zip(keys, values, strict=True)) for values in product(*_GBT_GRID.values())]
    rng = np.random.RandomState(seed + 1)
    order = sorted(int(i) for i in rng.permutation(len(combos))[:_GBT_SEARCH_SIZE])
    return [combos[i] for i in order]


def _fit_candidates(
    x_train: FloatArray, y_train: IntArray, x_val: FloatArray, y_val: IntArray, seed: int
) -> list[_Candidate]:
    candidates: list[_Candidate] = []
    y_train_f = y_train.astype(float)
    for params in _lr_candidates(seed):
        lr: Estimator = LogisticRegression(l2=params["l2"]).fit(x_train, y_train_f)
        candidates.append(
            _Candidate(
                lr,
                ModelAlgorithm.LOGISTIC_REGRESSION,
                {**params, "seed": seed},
                roc_auc(y_val, lr.predict_proba(x_val)),
            )
        )
    for params in _gbt_candidates(seed):
        gbt: Estimator = GradientBoostedTrees(random_state=seed, **params).fit(x_train, y_train_f)
        candidates.append(
            _Candidate(
                gbt,
                ModelAlgorithm.GRADIENT_BOOSTED_TREES,
                {**params, "seed": seed},
                roc_auc(y_val, gbt.predict_proba(x_val)),
            )
        )
    return candidates


def train_churn_pipeline(dataset: TrainingDataset, seed: int = 42) -> PipelineResult:
    """Run the full training protocol on an assembled dataset."""
    train_idx, val_idx, holdout_idx = time_aware_split(dataset.order_keys)

    scaler = StandardScaler().fit(dataset.x[train_idx])
    x_train = scaler.transform(dataset.x[train_idx])
    x_val = scaler.transform(dataset.x[val_idx])
    x_holdout = scaler.transform(dataset.x[holdout_idx])
    y_train, y_val, y_holdout = (
        dataset.y[train_idx],
        dataset.y[val_idx],
        dataset.y[holdout_idx],
    )

    candidates = _fit_candidates(x_train, y_train, x_val, y_val, seed)
    # Deterministic selection: highest validation AUC, ties broken by fit order.
    best_index = int(np.argmax([c.validation_auc for c in candidates]))
    best = candidates[best_index]

    # Calibrate the winner on the validation fold, then evaluate on the holdout.
    val_raw = best.estimator.predict_proba(x_val)
    calibrator, method = fit_calibrator(val_raw, y_val.astype(float))
    holdout_calibrated = calibrator.transform(best.estimator.predict_proba(x_holdout))
    metrics = evaluate(y_holdout, holdout_calibrated)

    model = TrainedChurnModel(
        scaler=scaler,
        estimator=best.estimator,
        calibrator=calibrator,
        feature_names=dataset.feature_names,
        feature_set_version="",  # set by the caller from the registry constant
        algorithm=best.algorithm,
    )
    candidate_scores = {
        f"{c.algorithm.value}[{i}]": round(c.validation_auc, 4) for i, c in enumerate(candidates)
    }
    return PipelineResult(
        model=model,
        algorithm=best.algorithm,
        hyperparameters=best.hyperparameters,
        calibration_method=method,
        metrics=metrics,
        validation_auc=best.validation_auc,
        n_train=int(train_idx.shape[0]),
        n_validation=int(val_idx.shape[0]),
        n_holdout=int(holdout_idx.shape[0]),
        candidate_scores=candidate_scores,
    )
