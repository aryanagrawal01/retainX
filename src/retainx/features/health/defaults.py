"""Default health weights and band thresholds (FR-CH-02, FR-CH-03).

These are the org-tunable knobs. Pillar *formulas* (pillars.py) are fixed in
M5; organizations tune the pillar weights and the band boundaries via Settings.
"""

from __future__ import annotations

from typing import Final

from retainx.domain.enums import HealthBand, HealthPillar

# Relative weight of each pillar in the composite (any positive scale; the
# engine normalizes by the sum). Usage and engagement lead because disengagement
# is the earliest churn signal.
DEFAULT_WEIGHTS: Final[dict[str, float]] = {
    HealthPillar.RFM: 1.0,
    HealthPillar.PURCHASE_BEHAVIOR: 1.0,
    HealthPillar.PRODUCT_USAGE: 1.5,
    HealthPillar.SUPPORT_INTERACTIONS: 1.0,
    HealthPillar.REFUNDS: 0.5,
    HealthPillar.PAYMENT_HISTORY: 1.0,
    HealthPillar.ENGAGEMENT: 1.5,
    HealthPillar.NPS: 1.0,
    HealthPillar.TENURE: 0.5,
}

# Lower bound (inclusive) of each band on the 0-100 scale; anything below the
# high_risk bound is critical (FR-CH-03).
DEFAULT_THRESHOLDS: Final[dict[str, float]] = {
    HealthBand.HEALTHY: 75.0,
    HealthBand.WARNING: 50.0,
    HealthBand.HIGH_RISK: 25.0,
}

DEFAULT_OBSERVATION_WINDOW_DAYS: Final[int] = 90
