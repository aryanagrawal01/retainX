"""As-of churn training-set assembly (ARCHITECTURE.md section 15.3).

Turns raw ``TrainingSnapshotRow`` records (each a feature snapshot joined with
its customer's churn outcome) into a numeric design matrix with leakage-safe
labels. The rules, applied per snapshot with cutoff ``T``:

- **Already churned** (``churned_at <= T``): dropped — the customer had already
  left by the observation time, so the row is not a valid at-risk observation.
- **Positive** (``T < churned_at <= T + horizon``): churned inside the label
  window.
- **Negative**: survived the whole window *and* the window has fully elapsed
  as of the reference time (``T + horizon <= now``).
- **Censored** (window not yet fully observed, no churn yet): dropped — the
  outcome is unknown, so labeling it either way would be a guess.

Features come strictly from the snapshot (computed as-of ``T`` by the registry),
and the label comes strictly from the window after ``T``; the two never overlap
in time. Feature columns follow the feature registry's declared order — the
single source of truth (FR-FE-03); this module never computes a feature.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import numpy as np
import numpy.typing as npt

from retainx.domain.read_models import TrainingSnapshotRow

FloatArray = npt.NDArray[np.float64]
IntArray = npt.NDArray[np.intp]


@dataclass(frozen=True)
class LabeledRow:
    """One assembled training row, kept for hashing/audit before vectorization."""

    snapshot_id: str
    label: int
    order_key: float


@dataclass(frozen=True)
class TrainingDataset:
    """A leakage-safe, vectorized churn training set."""

    x: FloatArray
    y: IntArray
    snapshot_ids: tuple[str, ...]
    order_keys: tuple[float, ...]
    feature_names: tuple[str, ...]
    horizon_days: int

    @property
    def n_rows(self) -> int:
        return int(self.x.shape[0])

    @property
    def n_positives(self) -> int:
        return int(self.y.sum())

    @property
    def n_negatives(self) -> int:
        return self.n_rows - self.n_positives


def feature_row(features: dict[str, object], feature_names: Sequence[str]) -> list[float]:
    """Extract an ordered feature vector from a snapshot's ``features`` dict;
    missing / null features impute to 0.0, the same convention feature consumers
    use elsewhere. Shared by training-set assembly and inference so a model
    always sees its inputs in the identical order it was trained on."""
    row: list[float] = []
    for name in feature_names:
        value = features.get(name)
        row.append(float(value) if value is not None else 0.0)  # type: ignore[arg-type]
    return row


def build_dataset(
    rows: Sequence[TrainingSnapshotRow],
    feature_names: Sequence[str],
    horizon_days: int,
    reference_now: datetime,
) -> TrainingDataset:
    """Assemble the as-of dataset. ``reference_now`` is the observation time
    against which censoring is decided (the service passes the clock)."""
    now_date = reference_now.astimezone(UTC).date()
    names = tuple(feature_names)

    vectors: list[list[float]] = []
    labels: list[int] = []
    snapshot_ids: list[str] = []
    order_keys: list[float] = []

    for row in rows:
        cutoff = row.computed_at.astimezone(UTC).date()
        horizon_end = cutoff + timedelta(days=horizon_days)
        churn = row.churned_at

        if churn is not None and churn <= cutoff:
            continue  # already churned by the observation time
        if churn is not None and cutoff < churn <= horizon_end:
            label = 1
        elif horizon_end <= now_date and (churn is None or churn > horizon_end):
            label = 0
        else:
            continue  # window not fully observed yet -> censored

        vectors.append(feature_row(row.features, names))
        labels.append(label)
        snapshot_ids.append(str(row.snapshot_id))
        order_keys.append(row.computed_at.timestamp())

    x = np.asarray(vectors, dtype=float).reshape(len(vectors), len(names))
    y = np.asarray(labels, dtype=np.intp)
    return TrainingDataset(
        x=x,
        y=y,
        snapshot_ids=tuple(snapshot_ids),
        order_keys=tuple(order_keys),
        feature_names=names,
        horizon_days=horizon_days,
    )
