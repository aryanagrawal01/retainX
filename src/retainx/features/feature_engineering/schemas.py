"""Feature-engineering DTOs."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from retainx.domain.entities import FeatureSnapshot
from retainx.features.feature_engineering.registry import FeatureDefinition


class FeatureDefinitionDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    dtype: str
    description: str
    sources: tuple[str, ...]

    @classmethod
    def from_definition(cls, definition: FeatureDefinition) -> FeatureDefinitionDTO:
        return cls(
            name=definition.name,
            dtype=definition.dtype,
            description=definition.description,
            sources=definition.sources,
        )


class FeatureRunResultDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    customers_processed: int
    feature_set_version: str
    computed_at: datetime


class BackfillCutoffResultDTO(BaseModel):
    """One historical cutoff's outcome, surfaced so the UI can show progress."""

    model_config = ConfigDict(frozen=True)

    cutoff: datetime
    snapshots_written: int
    snapshots_skipped: int


class BackfillResultDTO(BaseModel):
    """Result of a historical snapshot backfill run.

    ``snapshots_skipped`` counts ``(customer, cutoff)`` pairs that already
    existed — a rerun over unchanged history writes nothing and skips
    everything, which is the idempotency guarantee.
    """

    model_config = ConfigDict(frozen=True)

    feature_set_version: str
    horizon_days: int
    stride_days: int
    cutoffs: tuple[BackfillCutoffResultDTO, ...]
    snapshots_written: int
    snapshots_skipped: int

    @property
    def cutoff_count(self) -> int:
        return len(self.cutoffs)


class CustomerFeaturesDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    customer_id: UUID
    feature_set_version: str
    computed_at: datetime
    features: dict[str, float | None]

    @classmethod
    def from_entity(cls, snapshot: FeatureSnapshot) -> CustomerFeaturesDTO:
        return cls(
            customer_id=snapshot.customer_id,
            feature_set_version=snapshot.feature_set_version,
            computed_at=snapshot.computed_at,
            features=dict(snapshot.features),
        )
