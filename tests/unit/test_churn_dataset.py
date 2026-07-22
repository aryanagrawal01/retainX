"""As-of dataset assembly: labeling, censoring, and the leakage guard (15.3)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from retainx.domain.enums import CustomerStatus
from retainx.domain.read_models import TrainingSnapshotRow
from retainx.features.churn.schemas import SUPPORTED_HORIZONS, TrainRequest
from retainx.features.churn.training import build_dataset

NOW = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)
FEATURES = ("recency_days", "mrr", "last_nps")


def _row(
    *,
    days_ago: int,
    churn_days_ago: int | None,
    features: dict[str, object] | None = None,
    status: CustomerStatus = CustomerStatus.ACTIVE,
) -> TrainingSnapshotRow:
    computed_at = NOW - timedelta(days=days_ago)
    churned_at = None
    if churn_days_ago is not None:
        churned_at = (NOW - timedelta(days=churn_days_ago)).date()
    return TrainingSnapshotRow(
        snapshot_id=uuid4(),
        customer_id=uuid4(),
        feature_set_version="fs_v1",
        computed_at=computed_at,
        features=features or {"recency_days": 10.0, "mrr": 100.0, "last_nps": 8.0},
        customer_status=status if churned_at is None else CustomerStatus.CHURNED,
        churned_at=churned_at,
    )


def _build(rows: list[TrainingSnapshotRow], horizon: int = 90):  # noqa: ANN202
    return build_dataset(rows, FEATURES, horizon, NOW)


def test_churn_inside_window_is_positive() -> None:
    # Cutoff 200 days ago; churned 170 days ago -> 30 days into the 90d window.
    ds = _build([_row(days_ago=200, churn_days_ago=170)])
    assert ds.n_rows == 1
    assert ds.n_positives == 1


def test_survivor_with_elapsed_window_is_negative() -> None:
    ds = _build([_row(days_ago=200, churn_days_ago=None)])
    assert ds.n_rows == 1
    assert ds.n_positives == 0


def test_unobserved_window_is_censored_and_dropped() -> None:
    # Cutoff 30 days ago -> window ends 60 days in the future -> outcome unknown.
    ds = _build([_row(days_ago=30, churn_days_ago=None)])
    assert ds.n_rows == 0


def test_already_churned_before_cutoff_is_dropped() -> None:
    # Churn happened 250 days ago, before the 200-days-ago cutoff.
    ds = _build([_row(days_ago=200, churn_days_ago=250)])
    assert ds.n_rows == 0


def test_churn_after_window_is_negative_not_positive() -> None:
    # Cutoff 300 days ago, churn 150 days ago -> churn is well after the 90d
    # window (which ended 210 days ago), so the in-window outcome is "survived".
    ds = _build([_row(days_ago=300, churn_days_ago=150)])
    assert ds.n_rows == 1
    assert ds.n_positives == 0


def test_horizon_is_configurable() -> None:
    # Cutoff 200 days ago, churn 130 days ago (70 days after the cutoff).
    row = _row(days_ago=200, churn_days_ago=130)
    # Under a 90d horizon the window ends 110 days ago -> churn is inside -> positive.
    assert _build([row], horizon=90).n_positives == 1
    # Under a 60d horizon the window ends 140 days ago (observed) and the churn
    # is after it -> an in-window survivor -> a negative row, not a positive.
    ds60 = _build([row], horizon=60)
    assert ds60.n_rows == 1
    assert ds60.n_positives == 0


def test_missing_features_impute_to_zero_and_follow_registry_order() -> None:
    ds = _build([_row(days_ago=200, churn_days_ago=None, features={"mrr": 50.0})])
    assert ds.feature_names == FEATURES
    # recency_days and last_nps absent -> 0.0; mrr present at column index 1.
    assert ds.x[0].tolist() == [0.0, 50.0, 0.0]


def test_train_request_validates_horizon() -> None:
    for horizon in SUPPORTED_HORIZONS:
        assert TrainRequest(horizon_days=horizon).validated_horizon() == horizon
    with pytest.raises(ValueError, match="horizon_days"):
        TrainRequest(horizon_days=45).validated_horizon()


def test_features_come_only_from_the_snapshot() -> None:
    # The builder never recomputes features; whatever the as-of snapshot stored
    # is used verbatim (the leakage guard lives in when the snapshot was taken).
    ds = _build(
        [_row(days_ago=200, churn_days_ago=170, features={"recency_days": 5.0, "mrr": 1.0})]
    )
    assert ds.x[0, 0] == 5.0
    assert ds.x[0, 1] == 1.0
