"""Resolve stored org settings against defaults into effective config.

Used by both the settings service (to display) and the health service (to
score), so there is one place that fills in defaults for a missing or partial
settings row.
"""

from __future__ import annotations

from dataclasses import dataclass

from retainx.domain.entities import OrgSettings
from retainx.features.health.defaults import (
    DEFAULT_OBSERVATION_WINDOW_DAYS,
    DEFAULT_THRESHOLDS,
    DEFAULT_WEIGHTS,
)


@dataclass(frozen=True, slots=True)
class ResolvedSettings:
    health_weights: dict[str, float]
    health_thresholds: dict[str, float]
    observation_window_days: int


def resolve(settings: OrgSettings | None) -> ResolvedSettings:
    """Effective settings: stored values where present, defaults otherwise."""
    if settings is None:
        return ResolvedSettings(
            health_weights=dict(DEFAULT_WEIGHTS),
            health_thresholds=dict(DEFAULT_THRESHOLDS),
            observation_window_days=DEFAULT_OBSERVATION_WINDOW_DAYS,
        )
    weights = {**DEFAULT_WEIGHTS, **{k: float(v) for k, v in settings.health_weights.items()}}
    thresholds = {
        **DEFAULT_THRESHOLDS,
        **{k: float(v) for k, v in settings.health_thresholds.items()},
    }
    return ResolvedSettings(
        health_weights=weights,
        health_thresholds=thresholds,
        observation_window_days=settings.observation_window_days,
    )
