"""Segment and segment-membership repositories."""

from __future__ import annotations

from collections.abc import Mapping
from uuid import UUID, uuid4

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from retainx.domain.entities import Segment, SegmentMembership
from retainx.domain.enums import SegmentScheme
from retainx.infrastructure.repositories.base import OrgScopedRepository


class SqlSegmentRepository(OrgScopedRepository[Segment]):
    def __init__(self, session: Session) -> None:
        super().__init__(session, Segment)

    def upsert(
        self,
        org_id: UUID,
        scheme: SegmentScheme,
        name: str,
        description: str | None,
        profile: dict[str, object],
    ) -> Segment:
        existing = self._session.execute(
            self._scoped(org_id).where(Segment.scheme == scheme, Segment.name == name)
        ).scalar_one_or_none()
        if existing is not None:
            existing.description = description
            existing.profile = dict(profile)
            self._session.flush()
            return existing
        segment = Segment(
            id=uuid4(),
            org_id=org_id,
            scheme=scheme,
            name=name,
            description=description,
            profile=dict(profile),
        )
        self._session.add(segment)
        self._session.flush()  # assign id before memberships reference it
        return segment

    def list_by_scheme(self, org_id: UUID, scheme: SegmentScheme) -> list[Segment]:
        rows = (
            self._session.execute(
                self._scoped(org_id).where(Segment.scheme == scheme).order_by(Segment.name.asc())
            )
            .scalars()
            .all()
        )
        return list(rows)

    def get(self, org_id: UUID, segment_id: UUID) -> Segment | None:
        return self._session.execute(
            self._scoped(org_id).where(Segment.id == segment_id)
        ).scalar_one_or_none()


class SqlSegmentMembershipRepository(OrgScopedRepository[SegmentMembership]):
    def __init__(self, session: Session) -> None:
        super().__init__(session, SegmentMembership)

    def add(self, membership: SegmentMembership) -> None:
        self._session.add(membership)

    def delete_scheme(self, org_id: UUID, scheme: SegmentScheme) -> int:
        scheme_segments = (
            select(Segment.id)
            .where(Segment.org_id == org_id, Segment.scheme == scheme)
            .scalar_subquery()
        )
        result = self._session.execute(
            delete(SegmentMembership).where(
                SegmentMembership.org_id == org_id,
                SegmentMembership.segment_id.in_(scheme_segments),
            )
        )
        return result.rowcount

    def segments_for_customer(self, org_id: UUID, customer_id: UUID) -> list[Segment]:
        rows = (
            self._session.execute(
                select(Segment)
                .join(SegmentMembership, SegmentMembership.segment_id == Segment.id)
                .where(
                    SegmentMembership.org_id == org_id,
                    SegmentMembership.customer_id == customer_id,
                )
                .order_by(Segment.scheme.asc())
            )
            .scalars()
            .all()
        )
        return list(rows)

    def counts_by_scheme(self, org_id: UUID, scheme: SegmentScheme) -> Mapping[str, int]:
        rows = self._session.execute(
            select(Segment.name, func.count())
            .join(SegmentMembership, SegmentMembership.segment_id == Segment.id)
            .where(SegmentMembership.org_id == org_id, Segment.scheme == scheme)
            .group_by(Segment.name)
        ).all()
        return {name: count for name, count in rows}

    def customer_segment_map(self, org_id: UUID, scheme: SegmentScheme) -> Mapping[UUID, str]:
        rows = self._session.execute(
            select(SegmentMembership.customer_id, Segment.name)
            .join(Segment, SegmentMembership.segment_id == Segment.id)
            .where(SegmentMembership.org_id == org_id, Segment.scheme == scheme)
        ).all()
        return {customer_id: name for customer_id, name in rows}
