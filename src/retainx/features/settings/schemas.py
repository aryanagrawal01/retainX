"""Settings DTOs and requests."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from retainx.features.settings.config import ResolvedSettings


class OrgSettingsDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    health_weights: dict[str, float]
    health_thresholds: dict[str, float]
    observation_window_days: int

    @classmethod
    def from_resolved(cls, resolved: ResolvedSettings) -> OrgSettingsDTO:
        return cls(
            health_weights=resolved.health_weights,
            health_thresholds=resolved.health_thresholds,
            observation_window_days=resolved.observation_window_days,
        )


class UpdateHealthSettingsRequest(BaseModel):
    """Partial update; ``None`` fields are left unchanged."""

    health_weights: dict[str, float] | None = None
    health_thresholds: dict[str, float] | None = None
    observation_window_days: int | None = Field(default=None, ge=1, le=730)
