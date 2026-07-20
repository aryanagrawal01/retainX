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
