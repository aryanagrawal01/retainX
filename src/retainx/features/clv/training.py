"""As-of CLV training-set assembly (ARCHITECTURE.md section 15.6).

Mirrors ``features/churn/training.py``'s censoring discipline: a snapshot only
becomes a training row once its 365-day forward-revenue window has fully
elapsed relative to ``reference_now``, so a row is never labeled from data
that has not happened yet. Feature columns follow the feature registry's
declared order (FR-FE-03), via the same ``feature_row`` helper churn uses —
there is no second implementation.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import numpy as np
import numpy.typing as npt

from retainx.domain.read_models import ClvTrainingSnapshotRow
from retainx.features.churn.training import feature_row

FloatArray = npt.NDArray[np.float64]

_FORWARD_WINDOW_DAYS = 365


@dataclass(frozen=True)
class ClvTrainingDataset:
    """A leakage-safe, vectorized CLV regression training set."""

    x: FloatArray
    y: FloatArray
    snapshot_ids: tuple[str, ...]
    order_keys: tuple[float, ...]
    feature_names: tuple[str, ...]

    @property
    def n_rows(self) -> int:
        return int(self.x.shape[0])


def build_clv_dataset(
    rows: Sequence[ClvTrainingSnapshotRow],
    feature_names: Sequence[str],
    reference_now: datetime,
) -> ClvTrainingDataset:
    """Assemble the as-of CLV dataset; ``reference_now`` is the observation
    time against which window-elapsed censoring is decided."""
    now_date = reference_now.astimezone(UTC).date()
    names = tuple(feature_names)

    vectors: list[list[float]] = []
    labels: list[float] = []
    snapshot_ids: list[str] = []
    order_keys: list[float] = []

    for row in rows:
        cutoff = row.computed_at.astimezone(UTC).date()
        window_end = cutoff + timedelta(days=_FORWARD_WINDOW_DAYS)
        if window_end > now_date:
            continue  # forward window not fully observed yet -> censored

        vectors.append(feature_row(row.features, names))
        labels.append(float(row.forward_revenue_365d))
        snapshot_ids.append(str(row.snapshot_id))
        order_keys.append(row.computed_at.timestamp())

    x = np.asarray(vectors, dtype=float).reshape(len(vectors), len(names))
    y = np.asarray(labels, dtype=float)
    return ClvTrainingDataset(
        x=x,
        y=y,
        snapshot_ids=tuple(snapshot_ids),
        order_keys=tuple(order_keys),
        feature_names=names,
    )
