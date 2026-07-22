"""Self-contained, deterministic numpy estimators for binary classification.

RetainX cannot import scikit-learn or XGBoost in the supported runtime (their
native OpenMP initialization hangs the process — ADR-0008), so the churn
pipeline ships its own implementations:

- :class:`StandardScaler` — z-scoring, fit on train and reused at inference.
- :class:`LogisticRegression` — full-batch gradient descent with L2 (the
  baseline; the architecture's LogReg slot).
- :class:`GradientBoostedTrees` — gradient boosting of CART regression trees on
  the log-loss gradient (the primary model; the architecture's XGBoost slot).

Every estimator is deterministic: identical inputs and hyperparameters produce
identical fitted parameters, so a model is exactly reproducible from its seed
and training data. All estimators are plain classes holding numpy arrays, so a
fitted model pickles/joblib-dumps cleanly to an artifact.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import numpy.typing as npt

FloatArray = npt.NDArray[np.float64]
IntArray = npt.NDArray[np.intp]

# Probabilities are clipped away from 0/1 so log-odds and log-loss stay finite.
_EPS = 1e-7


def _f64(array: npt.ArrayLike) -> FloatArray:
    """Narrow a numpy result to ``float64`` (numpy's arithmetic stubs widen to
    ``floating[Any]``; this keeps the typed contract exact)."""
    return np.asarray(array, dtype=np.float64)


def sigmoid(z: FloatArray) -> FloatArray:
    """Numerically stable logistic function.

    Each branch is applied only to the elements it is safe for, so a large
    magnitude never overflows ``exp`` (unlike a plain ``np.where``, which would
    evaluate both branches for every element).
    """
    values = np.asarray(z, dtype=np.float64)
    out = np.empty_like(values)
    positive = values >= 0
    out[positive] = 1.0 / (1.0 + np.exp(-values[positive]))
    exp_negative = np.exp(values[~positive])
    out[~positive] = exp_negative / (1.0 + exp_negative)
    return out


class StandardScaler:
    """Z-scores features using statistics learned at fit time.

    Constant columns (zero variance) are scaled by 1.0 so they map to 0 rather
    than dividing by zero.
    """

    def __init__(self) -> None:
        self.mean_: FloatArray = np.zeros(0)
        self.scale_: FloatArray = np.ones(0)

    def fit(self, x: FloatArray) -> StandardScaler:
        self.mean_ = x.mean(axis=0)
        std = x.std(axis=0)
        self.scale_ = np.where(std > 0, std, 1.0)
        return self

    def transform(self, x: FloatArray) -> FloatArray:
        return _f64((x - self.mean_) / self.scale_)

    def fit_transform(self, x: FloatArray) -> FloatArray:
        return self.fit(x).transform(x)


class LogisticRegression:
    """L2-regularized logistic regression via deterministic full-batch gradient
    descent. Inputs are assumed already standardized."""

    def __init__(self, l2: float = 1.0, learning_rate: float = 0.1, n_iter: int = 500) -> None:
        self.l2 = l2
        self.learning_rate = learning_rate
        self.n_iter = n_iter
        self.coef_: FloatArray = np.zeros(0)
        self.intercept_: float = 0.0

    def fit(self, x: FloatArray, y: FloatArray) -> LogisticRegression:
        n_samples, n_features = x.shape
        w = np.zeros(n_features, dtype=float)
        b = 0.0
        for _ in range(self.n_iter):
            preds = sigmoid(x @ w + b)
            error = preds - y
            # L2 shrinks the weights but never the intercept.
            grad_w = (x.T @ error) / n_samples + self.l2 * w / n_samples
            grad_b = float(error.mean())
            w -= self.learning_rate * grad_w
            b -= self.learning_rate * grad_b
        self.coef_ = w
        self.intercept_ = b
        return self

    def decision_function(self, x: FloatArray) -> FloatArray:
        return _f64(x @ self.coef_ + self.intercept_)

    def predict_proba(self, x: FloatArray) -> FloatArray:
        return sigmoid(self.decision_function(x))


# --- Gradient-boosted trees -------------------------------------------------


@dataclass
class _TreeNode:
    """A CART regression-tree node. Leaves carry a value; internal nodes carry a
    split and two children."""

    value: float = 0.0
    feature: int = -1
    threshold: float = 0.0
    left: _TreeNode | None = None
    right: _TreeNode | None = None

    @property
    def is_leaf(self) -> bool:
        return self.left is None


class _RegressionTree:
    """A least-squares CART regression tree used as a boosting weak learner."""

    def __init__(self, max_depth: int, min_samples_leaf: int) -> None:
        self.max_depth = max_depth
        self.min_samples_leaf = min_samples_leaf
        self.root: _TreeNode = _TreeNode()

    def fit(self, x: FloatArray, target: FloatArray) -> _RegressionTree:
        self.root = self._build(x, target, depth=0)
        return self

    def _build(self, x: FloatArray, target: FloatArray, depth: int) -> _TreeNode:
        node = _TreeNode(value=float(target.mean()))
        if depth >= self.max_depth or target.shape[0] < 2 * self.min_samples_leaf:
            return node
        split = self._best_split(x, target)
        if split is None:
            return node
        feature, threshold = split
        mask = x[:, feature] <= threshold
        node.feature = feature
        node.threshold = threshold
        node.left = self._build(x[mask], target[mask], depth + 1)
        node.right = self._build(x[~mask], target[~mask], depth + 1)
        return node

    def _best_split(self, x: FloatArray, target: FloatArray) -> tuple[int, float] | None:
        n_samples, n_features = x.shape
        total_sum = float(target.sum())
        # A split is only accepted if its between-group sum of squares beats the
        # parent's (total^2 / n) — i.e. it genuinely reduces SSE.
        best_gain = total_sum * total_sum / n_samples
        best: tuple[int, float] | None = None
        left_n = np.arange(1, n_samples, dtype=float)  # left block size per split
        right_n = n_samples - left_n
        ml = self.min_samples_leaf
        size_ok = (left_n >= ml) & (right_n >= ml)
        for feature in range(n_features):
            col = x[:, feature]
            order = np.argsort(col, kind="mergesort")
            values = col[order]
            left_sum = np.cumsum(target[order])[:-1]
            right_sum = total_sum - left_sum
            gain = left_sum**2 / left_n + right_sum**2 / right_n
            distinct = values[:-1] != values[1:]
            valid = size_ok & distinct
            if not valid.any():
                continue
            candidate = np.where(valid, gain, -np.inf)
            k = int(np.argmax(candidate))
            if candidate[k] > best_gain:
                best_gain = float(candidate[k])
                best = (feature, float((values[k] + values[k + 1]) / 2.0))
        return best

    def predict(self, x: FloatArray) -> FloatArray:
        out = np.zeros(x.shape[0], dtype=float)
        self._predict_into(self.root, x, np.arange(x.shape[0]), out)
        return out

    def _predict_into(
        self, node: _TreeNode, x: FloatArray, rows: IntArray, out: FloatArray
    ) -> None:
        # Route whole index blocks with numpy masks instead of looping per row.
        if node.is_leaf or rows.shape[0] == 0:
            out[rows] = node.value
            return
        assert node.left is not None and node.right is not None
        goes_left = x[rows, node.feature] <= node.threshold
        self._predict_into(node.left, x, rows[goes_left], out)
        self._predict_into(node.right, x, rows[~goes_left], out)


@dataclass
class GradientBoostedTrees:
    """Gradient boosting of regression trees on the binary log-loss gradient.

    Deterministic when ``subsample == 1.0``; with subsampling, the row sample is
    drawn from a seeded RNG so runs remain reproducible for a fixed seed.
    """

    n_estimators: int = 100
    learning_rate: float = 0.1
    max_depth: int = 3
    min_samples_leaf: int = 5
    subsample: float = 1.0
    random_state: int = 42
    init_: float = 0.0
    trees_: list[_RegressionTree] = field(default_factory=list)

    def fit(self, x: FloatArray, y: FloatArray) -> GradientBoostedTrees:
        n_samples = x.shape[0]
        base_rate = float(np.clip(y.mean(), _EPS, 1 - _EPS))
        self.init_ = float(np.log(base_rate / (1 - base_rate)))
        self.trees_ = []
        raw = np.full(n_samples, self.init_, dtype=float)
        rng = np.random.RandomState(self.random_state)
        for _ in range(self.n_estimators):
            gradient = _f64(y - sigmoid(raw))
            if self.subsample < 1.0:
                sample_size = max(2 * self.min_samples_leaf, int(self.subsample * n_samples))
                idx = rng.choice(n_samples, size=sample_size, replace=False)
                tree = _RegressionTree(self.max_depth, self.min_samples_leaf).fit(
                    x[idx], gradient[idx]
                )
            else:
                tree = _RegressionTree(self.max_depth, self.min_samples_leaf).fit(x, gradient)
            raw += self.learning_rate * tree.predict(x)
            self.trees_.append(tree)
        return self

    def decision_function(self, x: FloatArray) -> FloatArray:
        raw = np.full(x.shape[0], self.init_, dtype=float)
        for tree in self.trees_:
            raw += self.learning_rate * tree.predict(x)
        return raw

    def predict_proba(self, x: FloatArray) -> FloatArray:
        return sigmoid(self.decision_function(x))
