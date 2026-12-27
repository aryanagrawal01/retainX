"""Reason-code taxonomy mapping (FR-RCA-01)."""

from __future__ import annotations

from retainx.features.root_cause.taxonomy import (
    COMPLAINT_VOLUME,
    LOW_ENGAGEMENT,
    USAGE_DECLINE,
    map_reason_codes,
)


def test_only_positive_contributions_become_reasons() -> None:
    # A negative contribution pushes toward "will stay" -> not a churn reason.
    drivers = [("usage_slope_90d", -2.0), ("tickets_90d", 1.5)]
    assert map_reason_codes(drivers) == [COMPLAINT_VOLUME]


def test_codes_are_deduplicated_preserving_first_rank() -> None:
    drivers = [
        ("usage_events_30d", 2.0),  # usage_decline
        ("days_since_last_login", 1.5),  # usage_decline again
        ("recency_days", 1.0),  # low_engagement
    ]
    assert map_reason_codes(drivers) == [USAGE_DECLINE, LOW_ENGAGEMENT]


def test_unmapped_features_are_skipped() -> None:
    # tenure_months has no reason mapping (a static trait, not a "cause").
    drivers = [("tenure_months", 3.0), ("tickets_90d", 1.0)]
    assert map_reason_codes(drivers) == [COMPLAINT_VOLUME]


def test_respects_limit() -> None:
    drivers = [
        ("usage_events_30d", 3.0),
        ("tickets_90d", 2.0),
        ("late_payment_count_365d", 1.0),
    ]
    assert map_reason_codes(drivers, limit=2) == [USAGE_DECLINE, COMPLAINT_VOLUME]


def test_no_positive_drivers_yields_no_reasons() -> None:
    assert map_reason_codes([("usage_events_30d", -1.0)]) == []
    assert map_reason_codes([]) == []
