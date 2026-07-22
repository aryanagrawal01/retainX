"""Time-aware train/validation/holdout splitting (ARCHITECTURE.md section 15.4).

Rows are ordered by their as-of cutoff and split into contiguous 60/20/20
blocks, so every validation and holdout row is at least as recent as every
training row. Future observations are therefore never shuffled into the past —
the split cannot leak outcome-time information backwards, which a random or
stratified shuffle would. Temporal ordering takes precedence over class
stratification; a degenerate single-class split surfaces honestly as a weak
metric rather than being hidden by reshuffling.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import numpy.typing as npt

IntArray = npt.NDArray[np.intp]

DEFAULT_TRAIN_FRAC = 0.60
DEFAULT_VAL_FRAC = 0.20


def time_aware_split(
    order_keys: Sequence[float],
    train_frac: float = DEFAULT_TRAIN_FRAC,
    val_frac: float = DEFAULT_VAL_FRAC,
) -> tuple[IntArray, IntArray, IntArray]:
    """Return ``(train_idx, val_idx, holdout_idx)`` as positional indices into
    the original rows, ordered so train precedes val precedes holdout in time.

    ``order_keys`` is a per-row sortable timestamp (e.g. epoch seconds). Ties
    keep input order via a stable sort, so the split is fully deterministic for
    a deterministically-ordered input.
    """
    keys = np.asarray(order_keys, dtype=float)
    order = np.argsort(keys, kind="mergesort")
    n = order.shape[0]
    train_end = int(n * train_frac)
    val_end = int(n * (train_frac + val_frac))
    return order[:train_end], order[train_end:val_end], order[val_end:]
