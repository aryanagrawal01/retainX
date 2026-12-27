"""Time-aware split: leakage-safe ordering and fractions (section 15.4)."""

from __future__ import annotations

import numpy as np

from retainx.ml.split import time_aware_split


def test_split_fractions_are_60_20_20() -> None:
    train, val, holdout = time_aware_split([float(i) for i in range(100)])
    assert train.shape[0] == 60
    assert val.shape[0] == 20
    assert holdout.shape[0] == 20


def test_no_future_row_precedes_a_training_row() -> None:
    # Deliberately shuffled input; the split must still order by time.
    keys = [5.0, 1.0, 9.0, 3.0, 7.0, 2.0, 8.0, 4.0, 6.0, 0.0]
    train, val, holdout = time_aware_split(keys)
    max_train = max(keys[i] for i in train)
    min_val = min(keys[i] for i in val)
    max_val = max(keys[i] for i in val)
    min_holdout = min(keys[i] for i in holdout)
    # Every validation/holdout row is at least as recent as every earlier block.
    assert max_train <= min_val
    assert max_val <= min_holdout


def test_partition_is_exhaustive_and_disjoint() -> None:
    train, val, holdout = time_aware_split([float(i) for i in range(50)])
    combined = np.concatenate([train, val, holdout])
    assert sorted(combined.tolist()) == list(range(50))


def test_stable_for_tied_keys() -> None:
    # Equal timestamps keep input order (stable sort) -> deterministic split.
    keys = [1.0] * 10
    a = time_aware_split(keys)
    b = time_aware_split(keys)
    assert np.array_equal(a[0], b[0])
    assert np.array_equal(a[2], b[2])
