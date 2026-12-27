"""Data profiler (FR-IMP-07).

Given the raw uploaded DataFrame, computes per-column null/cardinality/basic
statistics, IQR outlier counts, duplicate analysis, an overall data-health
score with human-readable issues, and — when a baseline profile from a prior
import is supplied — a drift comparison. Output is a JSON-serializable dict
stored on the ``DataProfile`` entity.

Pure and deterministic: operates only on the DataFrame it is given.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np
import pandas as pd

_TOP_VALUES = 5
_NUMERIC_SHARE_THRESHOLD = 0.5
_HIGH_NULL_RATE = 0.5
_IQR_MULTIPLIER = 1.5
_MIN_OUTLIER_SAMPLE = 4


@dataclass(frozen=True, slots=True)
class ColumnProfile:
    name: str
    inferred_type: str  # numeric | datetime | categorical
    count: int
    null_count: int
    null_rate: float
    distinct_count: int
    minimum: float | None = None
    maximum: float | None = None
    mean: float | None = None
    median: float | None = None
    std: float | None = None
    outlier_count: int | None = None
    top_values: dict[str, int] | None = None


@dataclass(frozen=True, slots=True)
class DriftReport:
    baseline_row_count: int
    row_count_delta: int
    row_count_pct_change: float | None
    new_columns: list[str]
    dropped_columns: list[str]
    # field name -> (baseline_null_rate, current_null_rate)
    null_rate_changes: dict[str, list[float]]


@dataclass(frozen=True, slots=True)
class ProfileReport:
    row_count: int
    column_count: int
    duplicate_row_count: int
    duplicate_row_rate: float
    columns: list[ColumnProfile]
    health_score: float
    health_issues: list[str]
    drift: DriftReport | None = field(default=None)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _as_float(value: Any) -> float | None:
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return None
    return round(float(value), 4)


def _infer_numeric(series: pd.Series) -> pd.Series | None:
    """Return a numeric series if at least half the non-null values parse."""
    non_null = series.dropna()
    if non_null.empty:
        return None
    numeric = pd.to_numeric(non_null, errors="coerce")
    if numeric.notna().mean() >= _NUMERIC_SHARE_THRESHOLD:
        return numeric.dropna()
    return None


def _infer_datetime(series: pd.Series) -> bool:
    non_null = series.dropna()
    if non_null.empty:
        return False
    parsed = pd.to_datetime(non_null, errors="coerce", format="mixed")
    return bool(parsed.notna().mean() >= _NUMERIC_SHARE_THRESHOLD)


def _outlier_count(numeric: pd.Series) -> int:
    if len(numeric) < _MIN_OUTLIER_SAMPLE:
        return 0
    q1 = float(numeric.quantile(0.25))
    q3 = float(numeric.quantile(0.75))
    iqr = q3 - q1
    if iqr == 0:
        return 0
    low = q1 - _IQR_MULTIPLIER * iqr
    high = q3 + _IQR_MULTIPLIER * iqr
    return int(((numeric < low) | (numeric > high)).sum())


def _profile_column(series: pd.Series, row_count: int) -> ColumnProfile:
    null_count = int(series.isna().sum())
    null_rate = round(null_count / row_count, 4) if row_count else 0.0
    distinct = int(series.dropna().nunique())

    numeric = _infer_numeric(series)
    if numeric is not None:
        return ColumnProfile(
            name=str(series.name),
            inferred_type="numeric",
            count=row_count,
            null_count=null_count,
            null_rate=null_rate,
            distinct_count=distinct,
            minimum=_as_float(numeric.min()),
            maximum=_as_float(numeric.max()),
            mean=_as_float(numeric.mean()),
            median=_as_float(numeric.median()),
            std=_as_float(numeric.std()) if len(numeric) > 1 else 0.0,
            outlier_count=_outlier_count(numeric),
        )

    inferred = "datetime" if _infer_datetime(series) else "categorical"
    top = series.dropna().astype(str).value_counts().head(_TOP_VALUES)
    return ColumnProfile(
        name=str(series.name),
        inferred_type=inferred,
        count=row_count,
        null_count=null_count,
        null_rate=null_rate,
        distinct_count=distinct,
        top_values={str(k): int(v) for k, v in top.items()},
    )


def _health(columns: list[ColumnProfile], duplicate_rate: float) -> tuple[float, list[str]]:
    issues: list[str] = []
    mean_null = sum(c.null_rate for c in columns) / len(columns) if columns else 0.0
    completeness = 1.0 - mean_null
    score = round(100.0 * completeness * (1.0 - duplicate_rate), 1)

    for column in columns:
        if column.null_rate >= _HIGH_NULL_RATE:
            issues.append(f"Column '{column.name}' is {round(column.null_rate * 100)}% empty")
        if column.outlier_count:
            issues.append(
                f"Column '{column.name}' has {column.outlier_count} statistical outlier(s)"
            )
    if duplicate_rate > 0:
        issues.append(f"{round(duplicate_rate * 100, 1)}% of rows are exact duplicates")
    return max(score, 0.0), issues


def _drift(columns: list[ColumnProfile], row_count: int, baseline: dict[str, Any]) -> DriftReport:
    baseline_rows = int(baseline.get("row_count", 0))
    baseline_cols = {c["name"]: c for c in baseline.get("columns", [])}
    current_names = {c.name for c in columns}

    null_changes: dict[str, list[float]] = {}
    for column in columns:
        prior = baseline_cols.get(column.name)
        if prior is not None:
            null_changes[column.name] = [
                round(float(prior["null_rate"]), 4),
                column.null_rate,
            ]

    pct = round((row_count - baseline_rows) / baseline_rows, 4) if baseline_rows else None
    return DriftReport(
        baseline_row_count=baseline_rows,
        row_count_delta=row_count - baseline_rows,
        row_count_pct_change=pct,
        new_columns=sorted(current_names - set(baseline_cols)),
        dropped_columns=sorted(set(baseline_cols) - current_names),
        null_rate_changes=null_changes,
    )


def profile_frame(frame: pd.DataFrame, baseline: dict[str, Any] | None = None) -> ProfileReport:
    """Profile ``frame``; when ``baseline`` (a prior profile dict) is given,
    include a drift comparison."""
    row_count = int(len(frame))
    duplicate_rows = int(frame.duplicated().sum())
    duplicate_rate = round(duplicate_rows / row_count, 4) if row_count else 0.0

    columns = [_profile_column(frame[col], row_count) for col in frame.columns]
    score, issues = _health(columns, duplicate_rate)
    drift = _drift(columns, row_count, baseline) if baseline else None

    return ProfileReport(
        row_count=row_count,
        column_count=int(frame.shape[1]),
        duplicate_row_count=duplicate_rows,
        duplicate_row_rate=duplicate_rate,
        columns=columns,
        health_score=score,
        health_issues=issues,
        drift=drift,
    )
