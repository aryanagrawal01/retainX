"""Probability calibration (FR-CP-03).

Maps a model's raw scores to calibrated probabilities so a predicted 0.7 means
roughly a 70% empirical churn rate. Two deterministic numpy calibrators:

- :class:`IsotonicCalibrator` — non-parametric, monotonic (pool-adjacent-
  violators). Used when there is enough validation data to support it.
- :class:`PlattCalibrator` — a one-dimensional logistic fit; used on smaller
  validation sets where isotonic would overfit.

The architecture (section 15.4) selects isotonic at >= 1000 validation rows,
else Platt; :func:`fit_calibrator` applies that rule.
"""

from __future__ import annotations

import numpy as np
import numpy.typing as npt

from retainx.ml.models import LogisticRegression, StandardScaler

FloatArray = npt.NDArray[np.float64]

# Validation-row threshold at or above which isotonic is preferred (section 15.4).
ISOTONIC_MIN_ROWS = 1000
_EPS = 1e-7


def _weighted_pav(values: FloatArray, weights: FloatArray) -> FloatArray:
    """Pool-adjacent-violators: the best non-decreasing fit to ``values`` under
    ``weights`` (least-squares)."""
    level_values: list[float] = []
    level_weights: list[float] = []
    for value, weight in zip(values, weights, strict=True):
        level_values.append(float(value))
        level_weights.append(float(weight))
        while len(level_values) > 1 and level_values[-2] > level_values[-1]:
            v2 = level_values.pop()
            w2 = level_weights.pop()
            v1 = level_values.pop()
            w1 = level_weights.pop()
            merged_w = w1 + w2
            level_values.append((v1 * w1 + v2 * w2) / merged_w)
            level_weights.append(merged_w)
    out: list[float] = []
    for block_value, block_weight in zip(level_values, level_weights, strict=True):
        out.extend([block_value] * int(round(block_weight)))
    return np.asarray(out, dtype=float)


class IsotonicCalibrator:
    """Monotonic non-parametric calibration via pool-adjacent-violators."""

    def __init__(self) -> None:
        self.x_thresholds_: FloatArray = np.zeros(0)
        self.y_calibrated_: FloatArray = np.zeros(0)

    def fit(self, raw: FloatArray, y: FloatArray) -> IsotonicCalibrator:
        order = np.argsort(raw, kind="stable")
        raw_sorted = raw[order]
        y_sorted = y[order].astype(float)
        # Aggregate ties on the raw score so xp is strictly increasing.
        unique_x, inverse, counts = np.unique(raw_sorted, return_inverse=True, return_counts=True)
        sums = np.zeros(unique_x.shape[0], dtype=float)
        np.add.at(sums, inverse, y_sorted)
        means = sums / counts
        fitted_per_row = _weighted_pav(means, counts.astype(float))
        # Take one calibrated value per unique x (first row of each block).
        block_starts = np.concatenate(([0], np.cumsum(counts)[:-1]))
        self.x_thresholds_ = unique_x
        self.y_calibrated_ = np.clip(fitted_per_row[block_starts], _EPS, 1 - _EPS)
        return self

    def transform(self, raw: FloatArray) -> FloatArray:
        if self.x_thresholds_.shape[0] == 1:
            return np.full(raw.shape[0], self.y_calibrated_[0], dtype=float)
        out: FloatArray = np.interp(raw, self.x_thresholds_, self.y_calibrated_)
        return out


class PlattCalibrator:
    """Parametric calibration: a one-dimensional logistic fit on the raw score."""

    def __init__(self) -> None:
        self._scaler = StandardScaler()
        self._lr = LogisticRegression(l2=0.0, learning_rate=0.5, n_iter=1000)

    def fit(self, raw: FloatArray, y: FloatArray) -> PlattCalibrator:
        feature = self._scaler.fit_transform(raw.reshape(-1, 1))
        self._lr.fit(feature, y.astype(float))
        return self

    def transform(self, raw: FloatArray) -> FloatArray:
        feature = self._scaler.transform(raw.reshape(-1, 1))
        return np.clip(self._lr.predict_proba(feature), _EPS, 1 - _EPS)


Calibrator = IsotonicCalibrator | PlattCalibrator


def fit_calibrator(raw: FloatArray, y: FloatArray) -> tuple[Calibrator, str]:
    """Fit isotonic or Platt per the section 15.4 rule; return the calibrator
    and the method name recorded in model metrics."""
    if raw.shape[0] >= ISOTONIC_MIN_ROWS:
        return IsotonicCalibrator().fit(raw, y), "isotonic"
    return PlattCalibrator().fit(raw, y), "platt"
