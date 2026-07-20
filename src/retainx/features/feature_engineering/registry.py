"""The feature registry — the single source of truth for model inputs (FR-FE-03).

Every feature in the ``fs_v1`` set is declared here exactly once: its name,
dtype, description, the source entities it reads, and a pure computation
function. Both inference (M4+) and model training (M7) consume this registry;
there is no second implementation anywhere.

Every computation is **as-of aware**: it receives ``inputs`` (already filtered
by the repository to strictly before the cutoff) and the ``as_of`` datetime,
and uses only data at or before that point. This is the leakage guard
(ARCHITECTURE.md section 15.3).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from retainx.domain.enums import PaymentStatus, Sentiment, TransactionType
from retainx.domain.read_models import FeatureInputs, OrderRow

FEATURE_SET_VERSION = "fs_v1"

# Value returned for "days since ..." features when the event never occurred —
# a large, finite sentinel that reads as "very stale" to a model.
NEVER = 9999.0

# Minimum points required to compute a slope / a two-point trend.
_MIN_SLOPE_POINTS = 2
_MIN_TREND_POINTS = 2
# Window length (days) used by usage_slope_90d.
_USAGE_SLOPE_DAYS = 90

# Transaction types that count as revenue-positive orders for RFM.
_ORDER_TYPES = frozenset(
    {TransactionType.PURCHASE, TransactionType.RENEWAL, TransactionType.UPGRADE}
)

# Ordinal encoding of common plan tiers; unknown plans encode as 0.
_PLAN_TIERS: dict[str, int] = {
    "free": 0,
    "trial": 0,
    "basic": 1,
    "starter": 1,
    "standard": 2,
    "growth": 3,
    "pro": 3,
    "professional": 3,
    "business": 4,
    "premium": 4,
    "enterprise": 5,
}

FeatureValue = float | None
ComputeFn = Callable[[FeatureInputs, datetime], FeatureValue]


@dataclass(frozen=True, slots=True)
class FeatureDefinition:
    name: str
    dtype: str
    description: str
    sources: tuple[str, ...]
    compute: ComputeFn


# --- Numeric helpers --------------------------------------------------------


def linear_slope(ys: Sequence[float]) -> float:
    """Least-squares slope of ``ys`` against x = 0, 1, ..., n-1."""
    n = len(ys)
    if n < _MIN_SLOPE_POINTS:
        return 0.0
    mean_x = (n - 1) / 2.0
    mean_y = sum(ys) / n
    numerator = sum((x - mean_x) * (y - mean_y) for x, y in enumerate(ys))
    denominator = sum((x - mean_x) ** 2 for x in range(n))
    return numerator / denominator if denominator else 0.0


def _as_of_date(as_of: datetime) -> date:
    return as_of.astimezone(UTC).date()


def _orders(inputs: FeatureInputs) -> list[OrderRow]:
    return [t for t in inputs.transactions if t.type in _ORDER_TYPES]


def _in_window(moment: datetime, as_of: datetime, days: int) -> bool:
    return as_of - timedelta(days=days) <= moment < as_of


def _in_date_window(day: date, as_of: datetime, days: int) -> bool:
    start = (as_of - timedelta(days=days)).astimezone(UTC).date()
    return start <= day < _as_of_date(as_of)


# --- RFM --------------------------------------------------------------------


def recency_days(inputs: FeatureInputs, as_of: datetime) -> FeatureValue:
    orders = _orders(inputs)
    if orders:
        last = max(o.occurred_at for o in orders)
        return float((as_of - last).days)
    if inputs.signup_date is not None:
        return float((_as_of_date(as_of) - inputs.signup_date).days)
    return NEVER


def frequency_90d(inputs: FeatureInputs, as_of: datetime) -> FeatureValue:
    return float(sum(1 for o in _orders(inputs) if _in_window(o.occurred_at, as_of, 90)))


def frequency_365d(inputs: FeatureInputs, as_of: datetime) -> FeatureValue:
    return float(sum(1 for o in _orders(inputs) if _in_window(o.occurred_at, as_of, 365)))


def monetary_90d(inputs: FeatureInputs, as_of: datetime) -> FeatureValue:
    return round(
        float(
            sum(float(o.amount) for o in _orders(inputs) if _in_window(o.occurred_at, as_of, 90))
        ),
        2,
    )


def monetary_365d(inputs: FeatureInputs, as_of: datetime) -> FeatureValue:
    return round(
        float(
            sum(float(o.amount) for o in _orders(inputs) if _in_window(o.occurred_at, as_of, 365))
        ),
        2,
    )


def avg_order_value(inputs: FeatureInputs, as_of: datetime) -> FeatureValue:
    freq = frequency_365d(inputs, as_of)
    money = monetary_365d(inputs, as_of)
    assert freq is not None and money is not None
    return round(money / freq, 2) if freq else 0.0


# --- Tenure / contract ------------------------------------------------------


def tenure_months(inputs: FeatureInputs, as_of: datetime) -> FeatureValue:
    if inputs.signup_date is None:
        return 0.0
    days = (_as_of_date(as_of) - inputs.signup_date).days
    return round(days / 30.44, 2)


def months_to_contract_end(inputs: FeatureInputs, as_of: datetime) -> FeatureValue:
    if inputs.contract_end_date is None:
        return 0.0
    days = (inputs.contract_end_date - _as_of_date(as_of)).days
    return round(days / 30.44, 2)


def mrr(inputs: FeatureInputs, _as_of: datetime) -> FeatureValue:
    return round(float(inputs.mrr), 2)


def plan_tier_encoded(inputs: FeatureInputs, _as_of: datetime) -> FeatureValue:
    if inputs.plan is None:
        return 0.0
    return float(_PLAN_TIERS.get(inputs.plan.strip().lower(), 0))


# --- Usage ------------------------------------------------------------------


def usage_events_30d(inputs: FeatureInputs, as_of: datetime) -> FeatureValue:
    return float(sum(1 for u in inputs.usage if _in_window(u.occurred_at, as_of, 30)))


def usage_slope_90d(inputs: FeatureInputs, as_of: datetime) -> FeatureValue:
    start = as_of - timedelta(days=_USAGE_SLOPE_DAYS)
    counts = [0.0] * _USAGE_SLOPE_DAYS
    for u in inputs.usage:
        if start <= u.occurred_at < as_of:
            index = (u.occurred_at - start).days
            if 0 <= index < _USAGE_SLOPE_DAYS:
                counts[index] += 1.0
    return round(linear_slope(counts), 6)


def days_since_last_login(inputs: FeatureInputs, as_of: datetime) -> FeatureValue:
    logins = [u.occurred_at for u in inputs.usage if u.event_type.strip().lower() == "login"]
    if not logins:
        return NEVER
    return float((as_of - max(logins)).days)


def active_days_ratio_30d(inputs: FeatureInputs, as_of: datetime) -> FeatureValue:
    active_days = {
        u.occurred_at.astimezone(UTC).date()
        for u in inputs.usage
        if _in_window(u.occurred_at, as_of, 30)
    }
    return round(len(active_days) / 30.0, 4)


# --- Support ----------------------------------------------------------------


def tickets_90d(inputs: FeatureInputs, as_of: datetime) -> FeatureValue:
    return float(sum(1 for t in inputs.tickets if _in_window(t.opened_at, as_of, 90)))


def open_ticket_count(inputs: FeatureInputs, as_of: datetime) -> FeatureValue:
    return float(sum(1 for t in inputs.tickets if t.closed_at is None or t.closed_at >= as_of))


def complaint_count_180d(inputs: FeatureInputs, as_of: datetime) -> FeatureValue:
    return float(
        sum(1 for t in inputs.tickets if t.is_complaint and _in_window(t.opened_at, as_of, 180))
    )


def avg_resolution_hours(inputs: FeatureInputs, as_of: datetime) -> FeatureValue:
    resolved = [
        (t.closed_at - t.opened_at).total_seconds() / 3600.0
        for t in inputs.tickets
        if t.closed_at is not None and _in_window(t.closed_at, as_of, 180)
    ]
    return round(sum(resolved) / len(resolved), 2) if resolved else 0.0


def negative_sentiment_ratio(inputs: FeatureInputs, as_of: datetime) -> FeatureValue:
    recent = [t for t in inputs.tickets if _in_window(t.opened_at, as_of, 180)]
    if not recent:
        return 0.0
    negative = sum(1 for t in recent if t.sentiment is Sentiment.NEGATIVE)
    return round(negative / len(recent), 4)


# --- Payments ---------------------------------------------------------------


def _paid_late(due: date, paid: date | None) -> bool:
    return paid is not None and paid > due


def late_payment_count_365d(inputs: FeatureInputs, as_of: datetime) -> FeatureValue:
    return float(
        sum(
            1
            for p in inputs.payments
            if _in_date_window(p.due_date, as_of, 365)
            and (p.status is PaymentStatus.LATE or _paid_late(p.due_date, p.paid_date))
        )
    )


def failed_payment_count_365d(inputs: FeatureInputs, as_of: datetime) -> FeatureValue:
    return float(
        sum(
            1
            for p in inputs.payments
            if p.status is PaymentStatus.FAILED and _in_date_window(p.due_date, as_of, 365)
        )
    )


def avg_days_late(inputs: FeatureInputs, as_of: datetime) -> FeatureValue:
    deltas = [
        (p.paid_date - p.due_date).days
        for p in inputs.payments
        if p.paid_date is not None
        and p.paid_date > p.due_date
        and _in_date_window(p.due_date, as_of, 365)
    ]
    return round(sum(deltas) / len(deltas), 2) if deltas else 0.0


# --- Commercial events ------------------------------------------------------


def refund_amount_365d(inputs: FeatureInputs, as_of: datetime) -> FeatureValue:
    return round(
        float(
            sum(
                abs(float(t.amount))
                for t in inputs.transactions
                if t.type is TransactionType.REFUND and _in_window(t.occurred_at, as_of, 365)
            )
        ),
        2,
    )


def downgrade_count_365d(inputs: FeatureInputs, as_of: datetime) -> FeatureValue:
    return float(
        sum(
            1
            for t in inputs.transactions
            if t.type is TransactionType.DOWNGRADE and _in_window(t.occurred_at, as_of, 365)
        )
    )


def upgrade_count_365d(inputs: FeatureInputs, as_of: datetime) -> FeatureValue:
    return float(
        sum(
            1
            for t in inputs.transactions
            if t.type is TransactionType.UPGRADE and _in_window(t.occurred_at, as_of, 365)
        )
    )


# --- Voice ------------------------------------------------------------------


def _nps_sorted(inputs: FeatureInputs) -> list[tuple[date, int]]:
    return sorted((n.responded_at, n.score) for n in inputs.nps)


def last_nps(inputs: FeatureInputs, _as_of: datetime) -> FeatureValue:
    responses = _nps_sorted(inputs)
    return float(responses[-1][1]) if responses else None


def nps_trend(inputs: FeatureInputs, _as_of: datetime) -> FeatureValue:
    responses = _nps_sorted(inputs)
    if len(responses) < _MIN_TREND_POINTS:
        return None
    return float(responses[-1][1] - responses[-2][1])


REGISTRY: tuple[FeatureDefinition, ...] = (
    FeatureDefinition(
        "recency_days", "float", "Days since the most recent order", ("transactions",), recency_days
    ),
    FeatureDefinition(
        "frequency_90d", "float", "Orders in the last 90 days", ("transactions",), frequency_90d
    ),
    FeatureDefinition(
        "frequency_365d", "float", "Orders in the last 365 days", ("transactions",), frequency_365d
    ),
    FeatureDefinition(
        "monetary_90d", "float", "Order value in the last 90 days", ("transactions",), monetary_90d
    ),
    FeatureDefinition(
        "monetary_365d",
        "float",
        "Order value in the last 365 days",
        ("transactions",),
        monetary_365d,
    ),
    FeatureDefinition(
        "avg_order_value",
        "float",
        "Average order value over 365 days",
        ("transactions",),
        avg_order_value,
    ),
    FeatureDefinition(
        "tenure_months", "float", "Months since signup", ("customer",), tenure_months
    ),
    FeatureDefinition(
        "months_to_contract_end",
        "float",
        "Months until contract end",
        ("customer",),
        months_to_contract_end,
    ),
    FeatureDefinition("mrr", "float", "Monthly recurring revenue", ("customer",), mrr),
    FeatureDefinition(
        "plan_tier_encoded", "float", "Ordinal plan tier", ("customer",), plan_tier_encoded
    ),
    FeatureDefinition(
        "usage_events_30d",
        "float",
        "Usage events in the last 30 days",
        ("usage",),
        usage_events_30d,
    ),
    FeatureDefinition(
        "usage_slope_90d", "float", "Trend of daily usage over 90 days", ("usage",), usage_slope_90d
    ),
    FeatureDefinition(
        "days_since_last_login",
        "float",
        "Days since the last login event",
        ("usage",),
        days_since_last_login,
    ),
    FeatureDefinition(
        "active_days_ratio_30d",
        "float",
        "Share of the last 30 days with any usage",
        ("usage",),
        active_days_ratio_30d,
    ),
    FeatureDefinition(
        "tickets_90d", "float", "Support tickets opened in 90 days", ("tickets",), tickets_90d
    ),
    FeatureDefinition(
        "open_ticket_count",
        "float",
        "Tickets open as of the cutoff",
        ("tickets",),
        open_ticket_count,
    ),
    FeatureDefinition(
        "complaint_count_180d",
        "float",
        "Complaints in the last 180 days",
        ("tickets",),
        complaint_count_180d,
    ),
    FeatureDefinition(
        "avg_resolution_hours",
        "float",
        "Average resolution time (180 days)",
        ("tickets",),
        avg_resolution_hours,
    ),
    FeatureDefinition(
        "negative_sentiment_ratio",
        "float",
        "Share of negative-sentiment tickets (180 days)",
        ("tickets",),
        negative_sentiment_ratio,
    ),
    FeatureDefinition(
        "late_payment_count_365d",
        "float",
        "Late payments in the last 365 days",
        ("payments",),
        late_payment_count_365d,
    ),
    FeatureDefinition(
        "failed_payment_count_365d",
        "float",
        "Failed payments in the last 365 days",
        ("payments",),
        failed_payment_count_365d,
    ),
    FeatureDefinition(
        "avg_days_late",
        "float",
        "Average days late on late payments (365 days)",
        ("payments",),
        avg_days_late,
    ),
    FeatureDefinition(
        "refund_amount_365d",
        "float",
        "Refund amount in the last 365 days",
        ("transactions",),
        refund_amount_365d,
    ),
    FeatureDefinition(
        "downgrade_count_365d",
        "float",
        "Downgrades in the last 365 days",
        ("transactions",),
        downgrade_count_365d,
    ),
    FeatureDefinition(
        "upgrade_count_365d",
        "float",
        "Upgrades in the last 365 days",
        ("transactions",),
        upgrade_count_365d,
    ),
    FeatureDefinition("last_nps", "float", "Most recent NPS score", ("nps",), last_nps),
    FeatureDefinition(
        "nps_trend", "float", "Change between the two most recent NPS scores", ("nps",), nps_trend
    ),
)

_NAMES = tuple(d.name for d in REGISTRY)
assert len(_NAMES) == len(set(_NAMES)), "duplicate feature name in registry"


def feature_names() -> tuple[str, ...]:
    return _NAMES


def compute_all(inputs: FeatureInputs, as_of: datetime) -> dict[str, FeatureValue]:
    """Compute every fs_v1 feature for one customer as of ``as_of``."""
    return {definition.name: definition.compute(inputs, as_of) for definition in REGISTRY}
