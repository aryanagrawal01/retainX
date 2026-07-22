"""Numpy estimators: separation, determinism, and scaling (ADR-0008)."""

from __future__ import annotations

import numpy as np

from retainx.ml.models import (
    GradientBoostedTrees,
    LogisticRegression,
    StandardScaler,
    sigmoid,
)


def _separable(n: int = 300, seed: int = 0) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.RandomState(seed)
    x = rng.randn(n, 4)
    logit = 2.0 * x[:, 0] - 1.5 * x[:, 1] + 0.5 * rng.randn(n)
    y = (rng.rand(n) < 1.0 / (1.0 + np.exp(-logit))).astype(np.intp)
    return x, y


def test_sigmoid_is_stable_and_bounded() -> None:
    z = np.array([-1000.0, 0.0, 1000.0])
    out = sigmoid(z)
    assert np.all((out >= 0.0) & (out <= 1.0))
    assert out[1] == 0.5
    assert not np.any(np.isnan(out))


def test_standard_scaler_zero_mean_unit_variance() -> None:
    x = np.array([[1.0, 10.0], [3.0, 10.0], [5.0, 10.0]])
    scaled = StandardScaler().fit_transform(x)
    assert np.allclose(scaled.mean(axis=0), 0.0)
    # Constant column is left at 0 (scaled by 1.0), never divided by zero.
    assert np.allclose(scaled[:, 1], 0.0)


def test_logistic_regression_separates_and_is_deterministic() -> None:
    x, y = _separable()
    scaler = StandardScaler().fit(x)
    xs = scaler.transform(x)
    a = LogisticRegression().fit(xs, y.astype(float)).predict_proba(xs)
    b = LogisticRegression().fit(xs, y.astype(float)).predict_proba(xs)
    assert np.array_equal(a, b)  # deterministic
    # Learns the signal: high-prob rows are mostly positive.
    assert ((a > 0.5).astype(np.intp) == y).mean() > 0.75


def test_gradient_boosted_trees_separates_and_is_deterministic() -> None:
    x, y = _separable()
    scaler = StandardScaler().fit(x)
    xs = scaler.transform(x)
    a = GradientBoostedTrees(n_estimators=40).fit(xs, y.astype(float)).predict_proba(xs)
    b = GradientBoostedTrees(n_estimators=40).fit(xs, y.astype(float)).predict_proba(xs)
    assert np.array_equal(a, b)
    assert ((a > 0.5).astype(np.intp) == y).mean() > 0.80  # fits training signal


def test_gbt_predictions_are_probabilities() -> None:
    x, y = _separable(120)
    model = GradientBoostedTrees(n_estimators=20).fit(x, y.astype(float))
    proba = model.predict_proba(x)
    assert np.all((proba >= 0.0) & (proba <= 1.0))


def test_gbt_with_subsampling_is_deterministic_and_bounded() -> None:
    x, y = _separable(150)
    a = GradientBoostedTrees(n_estimators=25, subsample=0.7, random_state=1).fit(
        x, y.astype(float)
    )
    b = GradientBoostedTrees(n_estimators=25, subsample=0.7, random_state=1).fit(
        x, y.astype(float)
    )
    pa, pb = a.predict_proba(x), b.predict_proba(x)
    assert np.array_equal(pa, pb)  # same seed -> identical stochastic sample
    assert np.all((pa >= 0.0) & (pa <= 1.0))


def test_regression_tree_with_no_valid_split_is_a_single_leaf() -> None:
    # A constant target admits no beneficial split -> the tree is one leaf.
    x, _ = _separable(30)
    constant = np.zeros(30)
    model = GradientBoostedTrees(n_estimators=3).fit(x, constant)
    preds = model.predict_proba(x)
    assert np.allclose(preds, preds[0])  # every row gets the same prediction
