from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from retainx.core.time import FixedClock, SystemClock


def test_system_clock_returns_aware_utc() -> None:
    now = SystemClock().now()
    assert now.tzinfo is not None
    assert now.utcoffset() == timedelta(0)


def test_fixed_clock_is_frozen_and_advances() -> None:
    start = datetime(2026, 7, 19, 12, 0, tzinfo=UTC)
    clock = FixedClock(start)
    assert clock.now() == start
    assert clock.now() == start  # frozen until advanced
    clock.advance(timedelta(minutes=90))
    assert clock.now() == start + timedelta(minutes=90)


def test_fixed_clock_rejects_naive_datetime() -> None:
    with pytest.raises(ValueError, match="aware"):
        FixedClock(datetime(2026, 7, 19, 12, 0))  # noqa: DTZ001  # naive on purpose
