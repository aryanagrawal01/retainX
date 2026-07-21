"""Pillar scoring functions (FR-CH-01).

Each pillar maps the fs_v1 feature vector to a 0-100 sub-score where higher is
healthier. Formulas are deterministic linear scalings against documented target
constants; they are the fixed "sane defaults" of M5 (organizations tune pillar
*weights* and band thresholds, not these formulas). Pure functions — no I/O.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping

from retainx.domain.enums import HealthPillar

Features = Mapping[str, float | None]

# --- Target / scaling constants ---------------------------------------------

_RECENCY_FLOOR_DAYS = 365.0  # recency at/after this scores 0
_FREQUENCY_TARGET = 12.0  # orders/year for full marks
_PURCHASE_90D_TARGET = 3.0  # orders in 90d for full marks
_USAGE_30D_TARGET = 30.0  # usage events in 30d for full marks
_LOGIN_STALE_DAYS = 30.0  # days since login at/after which recency scores 0
_TENURE_TARGET_MONTHS = 24.0  # tenure for full marks

_DOWNGRADE_PENALTY = 20.0
_UPGRADE_BONUS = 10.0
_SLOPE_ADJ_CAP = 20.0
_OPEN_TICKET_PENALTY = 10.0
_COMPLAINT_PENALTY = 15.0
_NEGATIVE_SENTIMENT_PENALTY = 40.0
_LATE_PAYMENT_PENALTY = 15.0
_FAILED_PAYMENT_PENALTY = 25.0
_DAYS_LATE_PENALTY = 2.0
_NPS_NEUTRAL = 50.0
_NPS_TREND_WEIGHT = 5.0
_CONTRACT_RENEWAL_WINDOW_MONTHS = 3.0
_CONTRACT_RENEWAL_PENALTY = 30.0


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def _f(features: Features, name: str) -> float:
    """Feature value as a float; a missing/None numeric feature reads as 0."""
    value = features.get(name)
    return float(value) if value is not None else 0.0


# --- Pillars ----------------------------------------------------------------


def rfm(features: Features) -> float:
    recency_score = _clamp(100.0 - _f(features, "recency_days") * (100.0 / _RECENCY_FLOOR_DAYS))
    frequency_score = _clamp(_f(features, "frequency_365d") * (100.0 / _FREQUENCY_TARGET))
    return round((recency_score + frequency_score) / 2.0, 2)


def purchase_behavior(features: Features) -> float:
    momentum = _clamp(_f(features, "frequency_90d") * (100.0 / _PURCHASE_90D_TARGET))
    downgrades = _f(features, "downgrade_count_365d") * _DOWNGRADE_PENALTY
    upgrades = _f(features, "upgrade_count_365d") * _UPGRADE_BONUS
    return round(_clamp(momentum - downgrades + upgrades), 2)


def product_usage(features: Features) -> float:
    activity = _clamp(_f(features, "usage_events_30d") * (100.0 / _USAGE_30D_TARGET))
    consistency = _clamp(_f(features, "active_days_ratio_30d") * 100.0)
    slope_adj = _clamp(_f(features, "usage_slope_90d") * 100.0, -_SLOPE_ADJ_CAP, _SLOPE_ADJ_CAP)
    return round(_clamp((activity + consistency) / 2.0 + slope_adj), 2)


def support_interactions(features: Features) -> float:
    penalty = (
        _f(features, "open_ticket_count") * _OPEN_TICKET_PENALTY
        + _f(features, "complaint_count_180d") * _COMPLAINT_PENALTY
        + _f(features, "negative_sentiment_ratio") * _NEGATIVE_SENTIMENT_PENALTY
    )
    return round(_clamp(100.0 - penalty), 2)


def refunds(features: Features) -> float:
    mrr = _f(features, "mrr")
    refund_amount = _f(features, "refund_amount_365d")
    reference = mrr * 12.0 if mrr > 0 else 1000.0
    penalty = _clamp(refund_amount / reference * 100.0)
    return round(_clamp(100.0 - penalty), 2)


def payment_history(features: Features) -> float:
    penalty = (
        _f(features, "late_payment_count_365d") * _LATE_PAYMENT_PENALTY
        + _f(features, "failed_payment_count_365d") * _FAILED_PAYMENT_PENALTY
        + _f(features, "avg_days_late") * _DAYS_LATE_PENALTY
    )
    return round(_clamp(100.0 - penalty), 2)


def engagement(features: Features) -> float:
    login_recency = _clamp(
        100.0 - _f(features, "days_since_last_login") * (100.0 / _LOGIN_STALE_DAYS)
    )
    activity = _clamp(_f(features, "active_days_ratio_30d") * 100.0)
    return round((login_recency + activity) / 2.0, 2)


def nps(features: Features) -> float:
    last = features.get("last_nps")
    if last is None:
        return round(_NPS_NEUTRAL, 2)
    base = float(last) * 10.0
    trend = features.get("nps_trend")
    adjustment = float(trend) * _NPS_TREND_WEIGHT if trend is not None else 0.0
    return round(_clamp(base + adjustment), 2)


def tenure(features: Features) -> float:
    tenure_score = _clamp(_f(features, "tenure_months") * (100.0 / _TENURE_TARGET_MONTHS))
    months_left = _f(features, "months_to_contract_end")
    penalty = 0.0
    # Penalize only a strictly-positive imminent renewal. A value of 0 means
    # "no contract end date" (the fs_v1 default), which is not a renewal risk.
    if 0.0 < months_left <= _CONTRACT_RENEWAL_WINDOW_MONTHS:
        penalty = (
            (_CONTRACT_RENEWAL_WINDOW_MONTHS - months_left)
            / _CONTRACT_RENEWAL_WINDOW_MONTHS
            * _CONTRACT_RENEWAL_PENALTY
        )
    return round(_clamp(tenure_score - penalty), 2)


PILLAR_FUNCTIONS: dict[HealthPillar, Callable[[Features], float]] = {
    HealthPillar.RFM: rfm,
    HealthPillar.PURCHASE_BEHAVIOR: purchase_behavior,
    HealthPillar.PRODUCT_USAGE: product_usage,
    HealthPillar.SUPPORT_INTERACTIONS: support_interactions,
    HealthPillar.REFUNDS: refunds,
    HealthPillar.PAYMENT_HISTORY: payment_history,
    HealthPillar.ENGAGEMENT: engagement,
    HealthPillar.NPS: nps,
    HealthPillar.TENURE: tenure,
}


def score_pillars(features: Features) -> dict[str, float]:
    """Every pillar sub-score, keyed by pillar value."""
    return {pillar.value: fn(features) for pillar, fn in PILLAR_FUNCTIONS.items()}
