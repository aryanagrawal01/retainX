"""Business reason-code taxonomy (ARCHITECTURE.md sections 3.11/16.1, FR-RCA).

A single, deterministic mapping from ``fs_v1`` feature names to the business
reason codes the recommendation engine's action-affinity map keys off (M10).
Defined once here — the single source of truth (FR-RCA-03: "extensible via
configuration, not code duplication") — and consumed by both scoring
(``churn/inference.py``, which stores the mapped codes on each prediction) and
the read-side ``RootCauseService``.

Not every ``fs_v1`` feature maps to a reason: static traits (tenure, plan
tier, MRR) are risk *modifiers*, not causal "reasons a customer is leaving",
so they are left unmapped and simply never surface as a reason code even if
they rank highly in the raw SHAP contribution.
"""

from __future__ import annotations

from collections.abc import Sequence

# The six reason codes the M10 recommendation engine's affinity map covers
# (ARCHITECTURE.md section 16.1). `price_increase` has no fs_v1 signal today
# (RetainX does not yet ingest price-change events) but is kept as a valid,
# documented code for that future data source.
USAGE_DECLINE = "usage_decline"
COMPLAINT_VOLUME = "complaint_volume"
LATE_PAYMENTS = "late_payments"
PRICE_INCREASE = "price_increase"
LOW_ENGAGEMENT = "low_engagement"
DOWNGRADE = "downgrade"

REASON_LABELS: dict[str, str] = {
    USAGE_DECLINE: "Declining product usage",
    COMPLAINT_VOLUME: "Support complaints",
    LATE_PAYMENTS: "Late or failed payments",
    PRICE_INCREASE: "Price sensitivity",
    LOW_ENGAGEMENT: "Low purchase engagement",
    DOWNGRADE: "Recent downgrade",
}

# Feature -> reason code. A feature's contribution only becomes a reason when
# it is signed *toward* churn (see root_cause.taxonomy.map_reason_codes).
FEATURE_TO_REASON: dict[str, str] = {
    # Usage
    "usage_events_30d": USAGE_DECLINE,
    "usage_slope_90d": USAGE_DECLINE,
    "days_since_last_login": USAGE_DECLINE,
    "active_days_ratio_30d": USAGE_DECLINE,
    # Support
    "tickets_90d": COMPLAINT_VOLUME,
    "open_ticket_count": COMPLAINT_VOLUME,
    "complaint_count_180d": COMPLAINT_VOLUME,
    "avg_resolution_hours": COMPLAINT_VOLUME,
    "negative_sentiment_ratio": COMPLAINT_VOLUME,
    "refund_amount_365d": COMPLAINT_VOLUME,
    # Payments
    "late_payment_count_365d": LATE_PAYMENTS,
    "failed_payment_count_365d": LATE_PAYMENTS,
    "avg_days_late": LATE_PAYMENTS,
    # Commercial
    "downgrade_count_365d": DOWNGRADE,
    # RFM / voice -> low engagement
    "recency_days": LOW_ENGAGEMENT,
    "frequency_90d": LOW_ENGAGEMENT,
    "frequency_365d": LOW_ENGAGEMENT,
    "monetary_90d": LOW_ENGAGEMENT,
    "monetary_365d": LOW_ENGAGEMENT,
    "avg_order_value": LOW_ENGAGEMENT,
    "last_nps": LOW_ENGAGEMENT,
    "nps_trend": LOW_ENGAGEMENT,
}


def map_reason_codes(top_drivers: Sequence[tuple[str, float]], limit: int = 3) -> list[str]:
    """Map ranked (feature, signed contribution) pairs to reason codes.

    Only *positive* contributions count — a feature that pushes the
    prediction toward "will stay" is not a reason the customer is leaving.
    Codes are deduplicated, preserving the rank order of their first
    (strongest) contributing feature, and capped at ``limit``.
    """
    codes: list[str] = []
    for feature, contribution in top_drivers:
        if contribution <= 0:
            continue
        code = FEATURE_TO_REASON.get(feature)
        if code is not None and code not in codes:
            codes.append(code)
        if len(codes) >= limit:
            break
    return codes
