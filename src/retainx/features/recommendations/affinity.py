"""Reason-code -> action affinity map (ARCHITECTURE.md section 16.1 step 1).

The candidate-generation step: for each of a customer's churn reason codes
(``root_cause/taxonomy.py``), the actions historically associated with
addressing that cause. Defined once here so recommendation generation and
any future admin-facing explanation of "why this action" read the same table.
"""

from __future__ import annotations

from collections.abc import Sequence

from retainx.features.root_cause.taxonomy import (
    COMPLAINT_VOLUME,
    DOWNGRADE,
    LATE_PAYMENTS,
    LOW_ENGAGEMENT,
    PRICE_INCREASE,
    USAGE_DECLINE,
)

AFFINITY_MAP: dict[str, tuple[str, ...]] = {
    USAGE_DECLINE: ("education_campaign", "free_trial", "dedicated_manager"),
    COMPLAINT_VOLUME: ("priority_support", "phone_call", "dedicated_manager"),
    LATE_PAYMENTS: ("payment_plan_call", "discount"),
    PRICE_INCREASE: ("discount", "loyalty_program", "premium_value_review"),
    LOW_ENGAGEMENT: ("email", "education_campaign", "loyalty_program"),
    DOWNGRADE: ("premium_upgrade_offer", "dedicated_manager"),
}


def candidate_action_codes(reason_codes: Sequence[str]) -> list[str]:
    """Ordered, deduplicated action codes across every reason code's affinity
    list — first occurrence wins the ordering, so the codes tied to the
    customer's strongest reason (index 0) are considered first."""
    seen: list[str] = []
    for code in reason_codes:
        for action_code in AFFINITY_MAP.get(code, ()):
            if action_code not in seen:
                seen.append(action_code)
    return seen
