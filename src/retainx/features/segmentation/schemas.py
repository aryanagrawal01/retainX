"""Segmentation DTOs."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from retainx.domain.entities import Segment
from retainx.domain.enums import SegmentScheme


class SegmentRunResultDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    scheme: SegmentScheme
    customers_assigned: int
    segments: int


class SegmentDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    scheme: SegmentScheme
    name: str
    description: str | None
    profile: dict[str, Any]

    @classmethod
    def from_entity(cls, segment: Segment) -> SegmentDTO:
        return cls(
            id=segment.id,
            scheme=segment.scheme,
            name=segment.name,
            description=segment.description,
            profile=dict(segment.profile),
        )


class SegmentStatDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    description: str | None
    customer_count: int


class SegmentSchemeStatsDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    scheme: SegmentScheme
    total_customers: int
    segments: tuple[SegmentStatDTO, ...]


class CustomerSegmentsDTO(BaseModel):
    """The segments a customer belongs to, one per scheme."""

    model_config = ConfigDict(frozen=True)

    customer_id: UUID
    segments: tuple[SegmentDTO, ...]
