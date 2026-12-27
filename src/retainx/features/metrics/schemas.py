"""System Health panel DTOs (ARCHITECTURE.md section 24)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class MetricCounterDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    metric_name: str
    count: int
    total: float
    average: float | None


class SystemHealthDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    window_days: int
    counters: tuple[MetricCounterDTO, ...]
