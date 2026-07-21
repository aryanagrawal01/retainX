"""Composite health score and band from pillar scores (FR-CH-01, FR-CH-03).

Pure: given a feature vector plus the org's weights and thresholds, produce a
0-100 composite, its band, and the per-pillar breakdown. Deterministic.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from retainx.domain.enums import HealthBand
from retainx.features.health.defaults import DEFAULT_THRESHOLDS, DEFAULT_WEIGHTS
from retainx.features.health.pillars import Features, score_pillars


@dataclass(frozen=True, slots=True)
class HealthResult:
    score: float
    band: HealthBand
    pillar_breakdown: dict[str, float]


def band_for(score: float, thresholds: Mapping[str, float]) -> HealthBand:
    if score >= thresholds.get(HealthBand.HEALTHY, DEFAULT_THRESHOLDS[HealthBand.HEALTHY]):
        return HealthBand.HEALTHY
    if score >= thresholds.get(HealthBand.WARNING, DEFAULT_THRESHOLDS[HealthBand.WARNING]):
        return HealthBand.WARNING
    if score >= thresholds.get(HealthBand.HIGH_RISK, DEFAULT_THRESHOLDS[HealthBand.HIGH_RISK]):
        return HealthBand.HIGH_RISK
    return HealthBand.CRITICAL


def compute_health(
    features: Features,
    weights: Mapping[str, float] | None = None,
    thresholds: Mapping[str, float] | None = None,
) -> HealthResult:
    """Weighted composite of the pillar sub-scores, plus band.

    ``weights``/``thresholds`` default to the built-in defaults; a pillar
    missing from ``weights`` contributes zero weight (it is effectively
    disabled), never a crash.
    """
    effective_weights = weights if weights is not None else DEFAULT_WEIGHTS
    effective_thresholds = thresholds if thresholds is not None else DEFAULT_THRESHOLDS

    pillars = score_pillars(features)
    total_weight = sum(max(0.0, effective_weights.get(name, 0.0)) for name in pillars)
    if total_weight <= 0.0:
        composite = 0.0
    else:
        weighted = sum(
            pillars[name] * max(0.0, effective_weights.get(name, 0.0)) for name in pillars
        )
        composite = weighted / total_weight

    composite = round(max(0.0, min(100.0, composite)), 2)
    return HealthResult(
        score=composite,
        band=band_for(composite, effective_thresholds),
        pillar_breakdown=pillars,
    )
