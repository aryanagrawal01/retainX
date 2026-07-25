"""Model evaluation metrics (FR-CP-05), all pure numpy.

Every metric takes true labels and predicted probabilities and returns plain
Python floats/ints, so the results are JSON-serializable straight into
``ml_models.metrics``. :func:`evaluate` bundles the full report the registry
stores and the UI renders.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

import numpy as np
import numpy.typing as npt

FloatArray = npt.NDArray[np.float64]
IntArray = npt.NDArray[np.intp]

DEFAULT_THRESHOLD = 0.5
DEFAULT_CALIBRATION_BINS = 10
_TOP_DECILE = 0.10


@dataclass(frozen=True)
class ConfusionMatrix:
    true_negatives: int
    false_positives: int
    false_negatives: int
    true_positives: int


@dataclass(frozen=True)
class CalibrationBin:
    lower: float
    upper: float
    count: int
    mean_predicted: float
    mean_actual: float


@dataclass(frozen=True)
class EvaluationReport:
    accuracy: float
    precision: float
    recall: float
    f1: float
    roc_auc: float
    pr_auc: float
    brier: float
    base_rate: float
    precision_at_top_decile: float
    threshold: float
    positives: int
    negatives: int
    confusion_matrix: ConfusionMatrix
    calibration_bins: tuple[CalibrationBin, ...]

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["confusion_matrix"] = asdict(self.confusion_matrix)
        data["calibration_bins"] = [asdict(b) for b in self.calibration_bins]
        return data


def _average_ranks(values: FloatArray) -> FloatArray:
    """1-based ranks with ties averaged (for the Mann-Whitney AUC)."""
    order = np.argsort(values, kind="mergesort")
    sorted_values = values[order]
    ranks = np.empty(values.shape[0], dtype=float)
    n = values.shape[0]
    i = 0
    while i < n:
        j = i
        while j + 1 < n and sorted_values[j + 1] == sorted_values[i]:
            j += 1
        ranks[order[i : j + 1]] = (i + j) / 2.0 + 1.0
        i = j + 1
    return ranks


def roc_auc(y_true: IntArray, y_prob: FloatArray) -> float:
    """Area under the ROC curve via the rank-sum identity. Returns 0.5 when only
    one class is present (undefined, treated as no discrimination)."""
    positives = y_true == 1
    n_pos = int(positives.sum())
    n_neg = int(y_true.shape[0] - n_pos)
    if n_pos == 0 or n_neg == 0:
        return 0.5
    ranks = _average_ranks(y_prob)
    rank_sum = float(ranks[positives].sum())
    return (rank_sum - n_pos * (n_pos + 1) / 2.0) / (n_pos * n_neg)


def pr_auc(y_true: IntArray, y_prob: FloatArray) -> float:
    """Average precision: the area under the precision-recall curve."""
    n_pos = int((y_true == 1).sum())
    if n_pos == 0:
        return 0.0
    order = np.argsort(-y_prob, kind="mergesort")
    y_sorted = y_true[order]
    tp = np.cumsum(y_sorted == 1)
    fp = np.cumsum(y_sorted == 0)
    precision = tp / np.maximum(tp + fp, 1)
    recall = tp / n_pos
    prev_recall = 0.0
    ap = 0.0
    for p, r in zip(precision, recall, strict=True):
        ap += (float(r) - prev_recall) * float(p)
        prev_recall = float(r)
    return ap


def brier_score(y_true: IntArray, y_prob: FloatArray) -> float:
    return float(np.mean((y_prob - y_true) ** 2))


def confusion_matrix(
    y_true: IntArray, y_prob: FloatArray, threshold: float = DEFAULT_THRESHOLD
) -> ConfusionMatrix:
    predicted = y_prob >= threshold
    actual = y_true == 1
    return ConfusionMatrix(
        true_negatives=int(np.sum(~predicted & ~actual)),
        false_positives=int(np.sum(predicted & ~actual)),
        false_negatives=int(np.sum(~predicted & actual)),
        true_positives=int(np.sum(predicted & actual)),
    )


def precision_at_top_decile(y_true: IntArray, y_prob: FloatArray) -> float:
    """Precision among the highest-scoring 10% of customers — the operational
    metric for a limited-capacity retention team."""
    n = y_true.shape[0]
    k = max(1, int(round(n * _TOP_DECILE)))
    top = np.argsort(-y_prob, kind="mergesort")[:k]
    return float((y_true[top] == 1).mean())


def calibration_bins(
    y_true: IntArray, y_prob: FloatArray, n_bins: int = DEFAULT_CALIBRATION_BINS
) -> tuple[CalibrationBin, ...]:
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    bins: list[CalibrationBin] = []
    for lower, upper in zip(edges[:-1], edges[1:], strict=True):
        # Half-open bins [lower, upper); the final bin is closed so p == 1.0 lands.
        if upper >= 1.0:
            in_bin = (y_prob >= lower) & (y_prob <= upper)
        else:
            in_bin = (y_prob >= lower) & (y_prob < upper)
        count = int(in_bin.sum())
        bins.append(
            CalibrationBin(
                lower=float(lower),
                upper=float(upper),
                count=count,
                mean_predicted=float(y_prob[in_bin].mean()) if count else 0.0,
                mean_actual=float((y_true[in_bin] == 1).mean()) if count else 0.0,
            )
        )
    return tuple(bins)


@dataclass(frozen=True)
class RegressionReport:
    """Holdout evaluation for a continuous-target model (CLV, section 15.6)."""

    rmse: float
    mae: float
    r2: float
    mean_actual: float
    mean_predicted: float
    n_holdout: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def rmse(y_true: FloatArray, y_pred: FloatArray) -> float:
    return float(np.sqrt(np.mean((y_true - y_pred) ** 2)))


def mae(y_true: FloatArray, y_pred: FloatArray) -> float:
    return float(np.mean(np.abs(y_true - y_pred)))


def r2_score(y_true: FloatArray, y_pred: FloatArray) -> float:
    """Coefficient of determination; 0.0 (not undefined) when the holdout
    target has zero variance, so a degenerate holdout never raises."""
    ss_res = float(np.sum((y_true - y_pred) ** 2))
    mean = float(y_true.mean())
    ss_tot = float(np.sum((y_true - mean) ** 2))
    return 1.0 - ss_res / ss_tot if ss_tot > 0 else 0.0


def evaluate_regression(y_true: FloatArray, y_pred: FloatArray) -> RegressionReport:
    return RegressionReport(
        rmse=rmse(y_true, y_pred),
        mae=mae(y_true, y_pred),
        r2=r2_score(y_true, y_pred),
        mean_actual=float(y_true.mean()),
        mean_predicted=float(y_pred.mean()),
        n_holdout=int(y_true.shape[0]),
    )


def evaluate(
    y_true: IntArray, y_prob: FloatArray, threshold: float = DEFAULT_THRESHOLD
) -> EvaluationReport:
    """The full evaluation report stored in the model registry."""
    cm = confusion_matrix(y_true, y_prob, threshold)
    tp, fp, fn = cm.true_positives, cm.false_positives, cm.false_negatives
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0
    accuracy = float(((y_prob >= threshold).astype(int) == y_true).mean())
    return EvaluationReport(
        accuracy=accuracy,
        precision=precision,
        recall=recall,
        f1=f1,
        roc_auc=roc_auc(y_true, y_prob),
        pr_auc=pr_auc(y_true, y_prob),
        brier=brier_score(y_true, y_prob),
        base_rate=float((y_true == 1).mean()),
        precision_at_top_decile=precision_at_top_decile(y_true, y_prob),
        threshold=threshold,
        positives=int((y_true == 1).sum()),
        negatives=int((y_true == 0).sum()),
        confusion_matrix=cm,
        calibration_bins=calibration_bins(y_true, y_prob),
    )
