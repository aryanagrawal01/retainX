"""Hand-computed unit tests for every fs_v1 feature (FR-FE, M4 exit criterion).

A fixed ``AS_OF`` anchors all events; each test seeds only the data its feature
reads and asserts the exact expected value computed by hand.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import pytest

from retainx.domain.enums import PaymentStatus, Sentiment, TransactionType
from retainx.domain.read_models import (
    FeatureInputs,
    NpsRow,
    OrderRow,
    PaymentRow,
    TicketRow,
    UsageRow,
)
from retainx.features.feature_engineering import registry as reg

AS_OF = datetime(2026, 7, 20, 12, 0, tzinfo=UTC)
CUSTOMER_ID = UUID("11111111-1111-1111-1111-111111111111")


def dt_before(days: int) -> datetime:
    return AS_OF - timedelta(days=days)


def date_before(days: int) -> date:
    return (AS_OF - timedelta(days=days)).date()


def make_inputs(**overrides: object) -> FeatureInputs:
    base: dict[str, object] = {
        "customer_id": CUSTOMER_ID,
        "signup_date": None,
        "contract_end_date": None,
        "mrr": Decimal("0"),
        "plan": None,
    }
    base.update(overrides)
    return FeatureInputs(**base)  # type: ignore[arg-type]


def order(days: int, amount: str, type_: TransactionType = TransactionType.PURCHASE) -> OrderRow:
    return OrderRow(dt_before(days), Decimal(amount), type_)


# --- linear_slope helper (exact) --------------------------------------------


@pytest.mark.parametrize(
    ("ys", "expected"),
    [([1, 2, 3], 1.0), ([3, 2, 1], -1.0), ([5, 5, 5], 0.0), ([0, 10], 10.0), ([7], 0.0)],
)
def test_linear_slope(ys: list[float], expected: float) -> None:
    assert reg.linear_slope(ys) == pytest.approx(expected)


# --- RFM --------------------------------------------------------------------


def test_recency_days_from_last_order() -> None:
    inputs = make_inputs(transactions=(order(10, "100"), order(40, "50")))
    assert reg.recency_days(inputs, AS_OF) == 10.0


def test_recency_days_falls_back_to_signup() -> None:
    inputs = make_inputs(signup_date=date_before(100))
    assert reg.recency_days(inputs, AS_OF) == 100.0


def test_recency_days_never() -> None:
    assert reg.recency_days(make_inputs(), AS_OF) == reg.NEVER


def test_frequency_windows() -> None:
    inputs = make_inputs(
        transactions=(order(10, "1"), order(80, "1"), order(100, "1"), order(400, "1"))
    )
    assert reg.frequency_90d(inputs, AS_OF) == 2.0  # 10 and 80 days ago
    assert reg.frequency_365d(inputs, AS_OF) == 3.0  # 10, 80, 100 (not 400)


def test_monetary_windows() -> None:
    inputs = make_inputs(transactions=(order(10, "100"), order(80, "50"), order(200, "30")))
    assert reg.monetary_90d(inputs, AS_OF) == 150.0
    assert reg.monetary_365d(inputs, AS_OF) == 180.0


def test_avg_order_value() -> None:
    inputs = make_inputs(transactions=(order(10, "100"), order(80, "50"), order(200, "30")))
    assert reg.avg_order_value(inputs, AS_OF) == 60.0  # 180 / 3


def test_avg_order_value_no_orders_is_zero() -> None:
    assert reg.avg_order_value(make_inputs(), AS_OF) == 0.0


def test_refunds_and_downgrades_are_not_orders() -> None:
    inputs = make_inputs(
        transactions=(
            order(10, "-40", TransactionType.REFUND),
            order(20, "100", TransactionType.DOWNGRADE),
        )
    )
    assert reg.frequency_365d(inputs, AS_OF) == 0.0
    assert reg.monetary_365d(inputs, AS_OF) == 0.0


# --- Tenure / contract ------------------------------------------------------


def test_tenure_months() -> None:
    inputs = make_inputs(signup_date=date_before(365))
    assert reg.tenure_months(inputs, AS_OF) == pytest.approx(365 / 30.44, abs=0.01)


def test_tenure_months_no_signup() -> None:
    assert reg.tenure_months(make_inputs(), AS_OF) == 0.0


def test_months_to_contract_end() -> None:
    inputs = make_inputs(contract_end_date=(AS_OF + timedelta(days=61)).date())
    assert reg.months_to_contract_end(inputs, AS_OF) == pytest.approx(61 / 30.44, abs=0.01)


def test_mrr() -> None:
    assert reg.mrr(make_inputs(mrr=Decimal("199.99")), AS_OF) == 199.99


@pytest.mark.parametrize(
    ("plan", "expected"),
    [("Enterprise", 5.0), ("pro", 3.0), ("BASIC", 1.0), ("unknown", 0.0), (None, 0.0)],
)
def test_plan_tier_encoded(plan: str | None, expected: float) -> None:
    assert reg.plan_tier_encoded(make_inputs(plan=plan), AS_OF) == expected


# --- Usage ------------------------------------------------------------------


def test_usage_events_30d() -> None:
    inputs = make_inputs(
        usage=(
            UsageRow(dt_before(5), "login"),
            UsageRow(dt_before(20), "click"),
            UsageRow(dt_before(40), "login"),
        )
    )
    assert reg.usage_events_30d(inputs, AS_OF) == 2.0


def test_usage_slope_empty_is_zero() -> None:
    assert reg.usage_slope_90d(make_inputs(), AS_OF) == 0.0


def test_usage_slope_recent_activity_is_positive() -> None:
    # Activity only in the recent part of the window -> upward trend.
    inputs = make_inputs(usage=tuple(UsageRow(dt_before(3), "x") for _ in range(5)))
    assert reg.usage_slope_90d(inputs, AS_OF) > 0


def test_usage_slope_old_activity_is_negative() -> None:
    inputs = make_inputs(usage=tuple(UsageRow(dt_before(85), "x") for _ in range(5)))
    assert reg.usage_slope_90d(inputs, AS_OF) < 0


def test_days_since_last_login() -> None:
    inputs = make_inputs(
        usage=(
            UsageRow(dt_before(7), "login"),
            UsageRow(dt_before(2), "click"),
            UsageRow(dt_before(30), "Login"),
        )
    )
    assert reg.days_since_last_login(inputs, AS_OF) == 7.0  # most recent LOGIN


def test_days_since_last_login_never() -> None:
    inputs = make_inputs(usage=(UsageRow(dt_before(1), "click"),))
    assert reg.days_since_last_login(inputs, AS_OF) == reg.NEVER


def test_active_days_ratio_30d() -> None:
    # Three events on two distinct days within 30d -> 2/30.
    inputs = make_inputs(
        usage=(
            UsageRow(dt_before(1), "x"),
            UsageRow(dt_before(1), "y"),
            UsageRow(dt_before(5), "z"),
            UsageRow(dt_before(45), "old"),
        )
    )
    assert reg.active_days_ratio_30d(inputs, AS_OF) == pytest.approx(2 / 30, abs=0.0001)


# --- Support ----------------------------------------------------------------


def ticket(
    opened: int,
    closed: int | None = None,
    *,
    complaint: bool = False,
    sentiment: Sentiment | None = None,
) -> TicketRow:
    return TicketRow(
        dt_before(opened), dt_before(closed) if closed is not None else None, complaint, sentiment
    )


def test_tickets_90d() -> None:
    inputs = make_inputs(tickets=(ticket(10), ticket(80), ticket(120)))
    assert reg.tickets_90d(inputs, AS_OF) == 2.0


def test_open_ticket_count() -> None:
    # Opened before as_of; one still open (no close), one closed after as_of.
    inputs = make_inputs(tickets=(ticket(10), ticket(20, 5), ticket(30, closed=-1)))
    # ticket(10): open. ticket(20,5): closed 5 days ago (< as_of) -> not open.
    # ticket(30, closed=-1): closed_at = AS_OF + 1 day >= as_of -> open.
    assert reg.open_ticket_count(inputs, AS_OF) == 2.0


def test_complaint_count_180d() -> None:
    inputs = make_inputs(
        tickets=(
            ticket(10, complaint=True),
            ticket(100, complaint=True),
            ticket(200, complaint=True),
            ticket(5),
        )
    )
    assert reg.complaint_count_180d(inputs, AS_OF) == 2.0


def test_avg_resolution_hours() -> None:
    # Two tickets closed within 180d: resolution 24h and 48h -> avg 36h.
    t1 = TicketRow(dt_before(10), dt_before(10) + timedelta(hours=24), False, None)
    t2 = TicketRow(dt_before(20), dt_before(20) + timedelta(hours=48), False, None)
    assert reg.avg_resolution_hours(make_inputs(tickets=(t1, t2)), AS_OF) == 36.0


def test_negative_sentiment_ratio() -> None:
    inputs = make_inputs(
        tickets=(
            ticket(10, sentiment=Sentiment.NEGATIVE),
            ticket(20, sentiment=Sentiment.POSITIVE),
            ticket(30, sentiment=Sentiment.NEGATIVE),
            ticket(40, sentiment=None),
        )
    )
    assert reg.negative_sentiment_ratio(inputs, AS_OF) == 0.5  # 2 of 4


# --- Payments ---------------------------------------------------------------


def payment(due: int, paid: int | None, status: PaymentStatus) -> PaymentRow:
    return PaymentRow(date_before(due), date_before(paid) if paid is not None else None, status)


def test_late_payment_count() -> None:
    inputs = make_inputs(
        payments=(
            payment(30, None, PaymentStatus.LATE),  # status late
            payment(60, 55, PaymentStatus.PAID),  # paid 5 days after due -> late
            payment(90, 92, PaymentStatus.PAID),  # paid before due -> on time
            payment(400, None, PaymentStatus.LATE),  # outside 365d
        )
    )
    assert reg.late_payment_count_365d(inputs, AS_OF) == 2.0


def test_failed_payment_count() -> None:
    inputs = make_inputs(
        payments=(payment(30, None, PaymentStatus.FAILED), payment(60, None, PaymentStatus.PAID))
    )
    assert reg.failed_payment_count_365d(inputs, AS_OF) == 1.0


def test_avg_days_late() -> None:
    # due 60 days ago, paid 55 days ago -> 5 days late; due 30, paid 20 -> 10 late.
    inputs = make_inputs(
        payments=(payment(60, 55, PaymentStatus.PAID), payment(30, 20, PaymentStatus.PAID))
    )
    assert reg.avg_days_late(inputs, AS_OF) == 7.5  # (5 + 10) / 2


def test_avg_days_late_none_is_zero() -> None:
    assert reg.avg_days_late(make_inputs(), AS_OF) == 0.0


# --- Commercial -------------------------------------------------------------


def test_refund_amount_365d() -> None:
    inputs = make_inputs(
        transactions=(
            order(10, "-40", TransactionType.REFUND),
            order(20, "-10", TransactionType.REFUND),
            order(400, "-99", TransactionType.REFUND),  # outside window
        )
    )
    assert reg.refund_amount_365d(inputs, AS_OF) == 50.0  # |−40| + |−10|


def test_downgrade_and_upgrade_counts() -> None:
    inputs = make_inputs(
        transactions=(
            order(10, "0", TransactionType.DOWNGRADE),
            order(20, "0", TransactionType.UPGRADE),
            order(30, "0", TransactionType.UPGRADE),
        )
    )
    assert reg.downgrade_count_365d(inputs, AS_OF) == 1.0
    assert reg.upgrade_count_365d(inputs, AS_OF) == 2.0


# --- Voice ------------------------------------------------------------------


def test_last_nps_and_trend() -> None:
    inputs = make_inputs(
        nps=(NpsRow(date_before(60), 6), NpsRow(date_before(10), 9), NpsRow(date_before(30), 7))
    )
    assert reg.last_nps(inputs, AS_OF) == 9.0  # most recent (10 days ago)
    assert reg.nps_trend(inputs, AS_OF) == 2.0  # 9 - 7 (10d ago minus 30d ago)


def test_last_nps_and_trend_missing() -> None:
    assert reg.last_nps(make_inputs(), AS_OF) is None
    assert reg.nps_trend(make_inputs(), AS_OF) is None
    one = make_inputs(nps=(NpsRow(date_before(5), 8),))
    assert reg.last_nps(one, AS_OF) == 8.0
    assert reg.nps_trend(one, AS_OF) is None  # need >= 2


# --- Registry integrity + compute_all ---------------------------------------


def test_registry_has_27_unique_features() -> None:
    names = reg.feature_names()
    assert len(names) == 27
    assert len(set(names)) == 27


def test_compute_all_returns_every_feature() -> None:
    values = reg.compute_all(make_inputs(mrr=Decimal("100")), AS_OF)
    assert set(values) == set(reg.feature_names())
    assert values["mrr"] == 100.0


# --- Leakage guard ----------------------------------------------------------


def test_window_boundary_excludes_the_cutoff_moment() -> None:
    # An order exactly at as_of must not count (windows are half-open [start, as_of)).
    at_cutoff = make_inputs(
        transactions=(OrderRow(AS_OF, Decimal("100"), TransactionType.PURCHASE),)
    )
    assert reg.frequency_90d(at_cutoff, AS_OF) == 0.0
    just_before = make_inputs(
        transactions=(
            OrderRow(AS_OF - timedelta(seconds=1), Decimal("100"), TransactionType.PURCHASE),
        )
    )
    assert reg.frequency_90d(just_before, AS_OF) == 1.0


def test_earlier_cutoff_ignores_later_events() -> None:
    # Computing as-of 100 days ago must ignore an order from 10 days ago.
    inputs = make_inputs(transactions=(order(10, "100"), order(120, "50")))
    earlier = AS_OF - timedelta(days=100)
    # As of `earlier`, only the 120-days-ago order (20 days before `earlier`) exists.
    assert reg.frequency_365d(inputs, earlier) == 1.0
    assert reg.monetary_365d(inputs, earlier) == 50.0
