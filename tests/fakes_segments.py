"""In-memory fakes for the M6 segmentation repositories."""

from __future__ import annotations

from collections.abc import Mapping
from uuid import UUID, uuid4

from retainx.domain.entities import Segment, SegmentMembership
from retainx.domain.enums import SegmentScheme


class InMemorySegmentRepository:
    def __init__(self) -> None:
        self.rows: dict[UUID, Segment] = {}

    def _find(self, org_id: UUID, scheme: SegmentScheme, name: str) -> Segment | None:
        return next(
            (
                s
                for s in self.rows.values()
                if s.org_id == org_id and s.scheme is scheme and s.name == name
            ),
            None,
        )

    def upsert(
        self,
        org_id: UUID,
        scheme: SegmentScheme,
        name: str,
        description: str | None,
        profile: dict[str, object],
    ) -> Segment:
        existing = self._find(org_id, scheme, name)
        if existing is not None:
            existing.description = description
            existing.profile = dict(profile)
            return existing
        segment = Segment(
            id=uuid4(),
            org_id=org_id,
            scheme=scheme,
            name=name,
            description=description,
            profile=dict(profile),
        )
        self.rows[segment.id] = segment
        return segment

    def list_by_scheme(self, org_id: UUID, scheme: SegmentScheme) -> list[Segment]:
        items = [s for s in self.rows.values() if s.org_id == org_id and s.scheme is scheme]
        items.sort(key=lambda s: s.name)
        return items

    def get(self, org_id: UUID, segment_id: UUID) -> Segment | None:
        segment = self.rows.get(segment_id)
        return segment if segment is not None and segment.org_id == org_id else None


class InMemorySegmentMembershipRepository:
    def __init__(self, segments: InMemorySegmentRepository) -> None:
        self._segments = segments
        self.rows: list[SegmentMembership] = []

    def add(self, membership: SegmentMembership) -> None:
        self.rows.append(membership)

    def _scheme_of(self, segment_id: UUID) -> SegmentScheme | None:
        segment = self._segments.rows.get(segment_id)
        return segment.scheme if segment else None

    def delete_scheme(self, org_id: UUID, scheme: SegmentScheme) -> int:
        keep = [
            m
            for m in self.rows
            if not (m.org_id == org_id and self._scheme_of(m.segment_id) is scheme)
        ]
        removed = len(self.rows) - len(keep)
        self.rows = keep
        return removed

    def segments_for_customer(self, org_id: UUID, customer_id: UUID) -> list[Segment]:
        result: list[Segment] = []
        for m in self.rows:
            if m.org_id == org_id and m.customer_id == customer_id:
                segment = self._segments.rows.get(m.segment_id)
                if segment is not None:
                    result.append(segment)
        result.sort(key=lambda s: s.scheme.value)
        return result

    def counts_by_scheme(self, org_id: UUID, scheme: SegmentScheme) -> Mapping[str, int]:
        counts: dict[str, int] = {}
        for m in self.rows:
            if m.org_id != org_id:
                continue
            segment = self._segments.rows.get(m.segment_id)
            if segment is not None and segment.scheme is scheme:
                counts[segment.name] = counts.get(segment.name, 0) + 1
        return counts

    def customer_segment_map(self, org_id: UUID, scheme: SegmentScheme) -> Mapping[UUID, str]:
        result: dict[UUID, str] = {}
        for m in self.rows:
            if m.org_id != org_id:
                continue
            segment = self._segments.rows.get(m.segment_id)
            if segment is not None and segment.scheme is scheme:
                result[m.customer_id] = segment.name
        return result
