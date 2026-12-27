"""Historical-backfill pure helpers: cutoff grid and the in-memory leakage cut.

``narrow_inputs`` re-implements the cutoff filter that
``SqlFeatureSourceRepository.load_inputs`` applies in SQL, so the service can
load once and re-cut in memory. If the two ever disagree the result is silent
training-on-the-future, so these tests pin the boundary semantics exactly.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest

from retainx.domain.enums import PaymentStatus, TransactionType
from retainx.domain.read_models import (
    FeatureInputs,
    NpsRow,
    OrderRow,
    PaymentRow,
    TicketRow,
    UsageRow,
)
from retainx.features.feature_engineering.backfill import (
    build_cutoffs,
    earliest_event,
    narrow_inputs,
    normalize_cutoff,
)

CUTOFF = datetime(2026, 6, 1, tzinfo=UTC)
IST = timezone(timedelta(hours=5, minutes=30))


def _inputs() -> FeatureInputs:
    """One customer with a row on each side of, and exactly on, the cutoff."""
    before, on, after = (
        CUTOFF - timedelta(days=1),
        CUTOFF,
        CUTOFF + timedelta(days=1),
    )
    return FeatureInputs(
        customer_id=uuid4(),
        signup_date=date(2024, 1, 1),
        contract_end_date=None,
        mrr=Decimal("100"),
        plan="pro",
        transactions=tuple(
            OrderRow(moment, Decimal("10"), TransactionType.PURCHASE)
            for moment in (before, on, after)
        ),
        usage=tuple(UsageRow(moment, "login") for moment in (before, on, after)),
        tickets=tuple(TicketRow(moment, None, False, None) for moment in (before, on, after)),
        payments=tuple(
            PaymentRow(moment.date(), None, PaymentStatus.PAID) for moment in (before, on, after)
        ),
        nps=tuple(NpsRow(moment.date(), 9) for moment in (before, on, after)),
    )


# --- Cutoff grid -------------------------------------------------------------


def test_cutoffs_are_normalized_to_utc_midnight() -> None:
    """Reruns must land on identical timestamps or dedup can never match."""
    start = datetime(2026, 1, 5, 13, 47, 11, 123456, tzinfo=UTC)
    cutoffs = build_cutoffs(start, start + timedelta(days=60), 30)
    assert all(
        c.hour == 0 and c.minute == 0 and c.second == 0 and c.microsecond == 0 for c in cutoffs
    )
    assert all(c.tzinfo == UTC for c in cutoffs)


def test_cutoffs_walk_the_stride_inclusive_of_end() -> None:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    cutoffs = build_cutoffs(start, start + timedelta(days=90), 30)
    assert cutoffs == (
        datetime(2026, 1, 1, tzinfo=UTC),
        datetime(2026, 1, 31, tzinfo=UTC),
        datetime(2026, 3, 2, tzinfo=UTC),
        datetime(2026, 4, 1, tzinfo=UTC),
    )


def test_cutoffs_empty_when_range_inverted() -> None:
    """How the service detects "not enough history to back-date into"."""
    start = datetime(2026, 6, 1, tzinfo=UTC)
    assert build_cutoffs(start, start - timedelta(days=1), 30) == ()


def test_cutoffs_single_when_start_equals_end() -> None:
    moment = datetime(2026, 6, 1, tzinfo=UTC)
    assert build_cutoffs(moment, moment, 30) == (moment,)


def test_zero_stride_rejected() -> None:
    moment = datetime(2026, 6, 1, tzinfo=UTC)
    with pytest.raises(ValueError, match="stride_days must be >= 1"):
        build_cutoffs(moment, moment, 0)


def test_normalize_cutoff_converts_to_utc_first() -> None:
    """02:30 IST is the previous day in UTC; the grid key must follow UTC."""
    aware = datetime(2026, 6, 1, 2, 30, tzinfo=IST)
    assert normalize_cutoff(aware) == datetime(2026, 5, 31, tzinfo=UTC)


# --- Leakage guard -----------------------------------------------------------


def test_narrow_drops_events_at_or_after_cutoff() -> None:
    """Strictly-before, matching load_inputs' ``occurred_at < as_of``. The row
    exactly ON the cutoff must be excluded, not included."""
    narrowed = narrow_inputs(_inputs(), CUTOFF)
    assert len(narrowed.transactions) == 1
    assert len(narrowed.usage) == 1
    assert len(narrowed.tickets) == 1
    assert narrowed.transactions[0].occurred_at < CUTOFF
    assert narrowed.usage[0].occurred_at < CUTOFF
    assert narrowed.tickets[0].opened_at < CUTOFF


def test_narrow_uses_date_comparison_for_payments_and_nps() -> None:
    """load_inputs compares these against ``as_of.date()``, not the datetime."""
    narrowed = narrow_inputs(_inputs(), CUTOFF)
    assert len(narrowed.payments) == 1
    assert len(narrowed.nps) == 1
    assert narrowed.payments[0].due_date < CUTOFF.date()
    assert narrowed.nps[0].responded_at < CUTOFF.date()


def test_narrow_preserves_customer_attributes() -> None:
    original = _inputs()
    narrowed = narrow_inputs(original, CUTOFF)
    assert narrowed.customer_id == original.customer_id
    assert narrowed.signup_date == original.signup_date
    assert narrowed.mrr == original.mrr
    assert narrowed.plan == original.plan


def test_narrowing_is_monotonic() -> None:
    """An older cutoff can never admit more data than a newer one."""
    original = _inputs()
    older = narrow_inputs(original, CUTOFF - timedelta(days=30))
    newer = narrow_inputs(original, CUTOFF + timedelta(days=30))
    assert len(older.transactions) <= len(newer.transactions)
    assert len(older.usage) <= len(newer.usage)


def test_narrow_twice_is_same_as_once() -> None:
    """Re-cutting an already-cut set changes nothing — the service narrows from
    a set loaded at the newest cutoff, so this must hold."""
    once = narrow_inputs(_inputs(), CUTOFF)
    twice = narrow_inputs(once, CUTOFF)
    assert len(once.transactions) == len(twice.transactions)
    assert len(once.usage) == len(twice.usage)
    assert len(once.nps) == len(twice.nps)


# --- Earliest event ----------------------------------------------------------


def test_earliest_event_spans_all_five_streams() -> None:
    assert earliest_event([_inputs()]) == CUTOFF - timedelta(days=1)


def test_earliest_event_none_without_history() -> None:
    """Drives the insufficient-history error rather than an empty grid."""
    bare = FeatureInputs(
        customer_id=uuid4(),
        signup_date=None,
        contract_end_date=None,
        mrr=Decimal("0"),
        plan=None,
    )
    assert earliest_event([bare]) is None
    assert earliest_event([]) is None
