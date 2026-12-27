"""Evaluation metrics with hand-computed expected values (FR-CP-05)."""

from __future__ import annotations

import numpy as np
import pytest

from retainx.ml.evaluation import (
    brier_score,
    calibration_bins,
    confusion_matrix,
    evaluate,
    pr_auc,
    precision_at_top_decile,
    roc_auc,
)

# A fixed 4-row example whose metrics are all hand-computable.
_Y = np.array([0, 0, 1, 1], dtype=np.intp)
_P = np.array([0.1, 0.4, 0.35, 0.8], dtype=float)


def test_roc_auc_matches_rank_computation() -> None:
    # 3 of 4 positive/negative pairs are correctly ordered -> 0.75.
    assert roc_auc(_Y, _P) == pytest.approx(0.75)


def test_roc_auc_perfect_and_single_class() -> None:
    assert roc_auc(_Y, np.array([0.1, 0.2, 0.8, 0.9])) == pytest.approx(1.0)
    # Undefined with one class present -> 0.5 (no discrimination).
    assert roc_auc(np.array([1, 1, 1], dtype=np.intp), np.array([0.2, 0.5, 0.9])) == 0.5


def test_pr_auc_average_precision() -> None:
    assert pr_auc(_Y, _P) == pytest.approx(0.8333333, abs=1e-6)


def test_pr_auc_is_zero_without_positives() -> None:
    assert pr_auc(np.array([0, 0, 0], dtype=np.intp), np.array([0.2, 0.5, 0.9])) == 0.0


def test_brier_score() -> None:
    # (0.01 + 0.16 + 0.4225 + 0.04) / 4 = 0.158125
    assert brier_score(_Y, _P) == pytest.approx(0.158125, abs=1e-6)


def test_confusion_matrix_at_half_threshold() -> None:
    cm = confusion_matrix(_Y, _P)
    assert (cm.true_negatives, cm.false_positives, cm.false_negatives, cm.true_positives) == (
        2,
        0,
        1,
        1,
    )


def test_precision_at_top_decile_picks_highest_scored() -> None:
    # Top row by score (0.8) is a true positive -> precision 1.0.
    assert precision_at_top_decile(_Y, _P) == pytest.approx(1.0)


def test_calibration_bins_partition_all_rows() -> None:
    bins = calibration_bins(_Y, _P, n_bins=10)
    assert len(bins) == 10
    assert sum(b.count for b in bins) == _Y.shape[0]
    # p == 1.0 must land in the final closed bin, not fall off the edge.
    edge = calibration_bins(np.array([1], dtype=np.intp), np.array([1.0]))
    assert edge[-1].count == 1


def test_evaluate_bundles_all_metrics() -> None:
    report = evaluate(_Y, _P)
    assert report.accuracy == pytest.approx(0.75)
    assert report.precision == pytest.approx(1.0)
    assert report.recall == pytest.approx(0.5)
    assert report.f1 == pytest.approx(0.6666667, abs=1e-6)
    assert report.base_rate == pytest.approx(0.5)
    assert report.positives == 2
    assert report.negatives == 2
    # The report round-trips to a JSON-serializable dict for the registry.
    as_dict = report.to_dict()
    assert as_dict["confusion_matrix"]["true_positives"] == 1
    assert len(as_dict["calibration_bins"]) == 10
