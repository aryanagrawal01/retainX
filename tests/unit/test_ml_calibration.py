"""Probability calibration: monotonicity, correctness, and selection rule."""

from __future__ import annotations

import numpy as np

from retainx.ml.calibration import (
    ISOTONIC_MIN_ROWS,
    IsotonicCalibrator,
    PlattCalibrator,
    fit_calibrator,
)


def test_isotonic_is_monotonic_non_decreasing() -> None:
    rng = np.random.RandomState(0)
    raw = np.sort(rng.rand(200))
    # Higher raw score -> higher churn rate, plus noise.
    y = (rng.rand(200) < raw).astype(float)
    calibrated = IsotonicCalibrator().fit(raw, y).transform(raw)
    assert np.all(np.diff(calibrated) >= -1e-9)  # never decreases
    assert np.all((calibrated >= 0.0) & (calibrated <= 1.0))


def test_isotonic_recovers_rate_on_clean_steps() -> None:
    # Two clean groups: low scores never churn, high scores always do.
    raw = np.array([0.1, 0.1, 0.1, 0.9, 0.9, 0.9])
    y = np.array([0.0, 0.0, 0.0, 1.0, 1.0, 1.0])
    calibrated = IsotonicCalibrator().fit(raw, y).transform(np.array([0.1, 0.9]))
    assert calibrated[0] < 0.05
    assert calibrated[1] > 0.95


def test_platt_outputs_calibrated_probabilities() -> None:
    rng = np.random.RandomState(1)
    raw = rng.rand(100)
    y = (rng.rand(100) < raw).astype(float)
    calibrated = PlattCalibrator().fit(raw, y).transform(raw)
    assert np.all((calibrated >= 0.0) & (calibrated <= 1.0))
    # Platt is monotonic in the raw score.
    order = np.argsort(raw)
    assert np.all(np.diff(calibrated[order]) >= -1e-9)


def test_isotonic_with_a_single_raw_value() -> None:
    # All raw scores identical -> a single threshold; transform is constant.
    raw = np.full(20, 0.5)
    y = np.array([1.0] * 8 + [0.0] * 12)
    calibrated = IsotonicCalibrator().fit(raw, y).transform(np.array([0.5, 0.9]))
    assert np.allclose(calibrated, calibrated[0])
    assert 0.0 <= calibrated[0] <= 1.0


def test_fit_calibrator_selects_by_validation_size() -> None:
    rng = np.random.RandomState(2)
    small_raw = rng.rand(50)
    small_y = (rng.rand(50) < small_raw).astype(float)
    _, method = fit_calibrator(small_raw, small_y)
    assert method == "platt"

    big_raw = rng.rand(ISOTONIC_MIN_ROWS)
    big_y = (rng.rand(ISOTONIC_MIN_ROWS) < big_raw).astype(float)
    _, method = fit_calibrator(big_raw, big_y)
    assert method == "isotonic"
