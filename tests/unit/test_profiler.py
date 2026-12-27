"""Data profiler behavior (FR-IMP-07)."""

from __future__ import annotations

import pandas as pd

from retainx.features.profiling.profiler import profile_frame


def _frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "id": ["1", "2", "3", "4"],
            "mrr": ["100", "110", "90", "5000"],  # 5000 is an outlier
            "region": ["EMEA", "EMEA", None, "APAC"],
        }
    )


def test_row_and_column_counts() -> None:
    report = profile_frame(_frame())
    assert report.row_count == 4
    assert report.column_count == 3


def test_null_analysis() -> None:
    report = profile_frame(_frame())
    region = next(c for c in report.columns if c.name == "region")
    assert region.null_count == 1
    assert region.null_rate == 0.25


def test_numeric_stats_and_outlier() -> None:
    report = profile_frame(_frame())
    mrr = next(c for c in report.columns if c.name == "mrr")
    assert mrr.inferred_type == "numeric"
    assert mrr.minimum == 90.0
    assert mrr.maximum == 5000.0
    assert mrr.outlier_count == 1


def test_categorical_top_values() -> None:
    report = profile_frame(_frame())
    region = next(c for c in report.columns if c.name == "region")
    assert region.inferred_type == "categorical"
    assert region.top_values is not None
    assert region.top_values["EMEA"] == 2


def test_duplicate_detection() -> None:
    frame = pd.DataFrame({"a": ["1", "1"], "b": ["x", "x"]})
    report = profile_frame(frame)
    assert report.duplicate_row_count == 1
    assert any("duplicate" in issue for issue in report.health_issues)


def test_health_score_perfect_data_is_high() -> None:
    frame = pd.DataFrame({"a": ["1", "2", "3"], "b": ["x", "y", "z"]})
    report = profile_frame(frame)
    assert report.health_score == 100.0
    assert report.health_issues == []


def test_high_null_column_flagged() -> None:
    frame = pd.DataFrame({"a": ["1", None, None, None]})
    report = profile_frame(frame)
    assert any("empty" in issue for issue in report.health_issues)


def test_drift_against_baseline() -> None:
    baseline = profile_frame(pd.DataFrame({"id": ["1", "2"], "region": ["EMEA", "APAC"]})).to_dict()
    current = profile_frame(
        pd.DataFrame({"id": ["1", "2", "3"], "product": ["A", "B", "C"]}),
        baseline=baseline,
    )
    assert current.drift is not None
    assert current.drift.baseline_row_count == 2
    assert current.drift.row_count_delta == 1
    assert "product" in current.drift.new_columns
    assert "region" in current.drift.dropped_columns


def test_profile_is_json_serializable() -> None:
    import json

    report = profile_frame(_frame())
    # Round-trips without error and preserves the health score.
    restored = json.loads(json.dumps(report.to_dict()))
    assert restored["health_score"] == report.health_score
