"""SegmentationService: RFM, value tiers, and behavioral clustering (FR-SEG).

Each run reads the latest feature snapshot per customer, computes assignments,
upserts the scheme's segments, replaces that scheme's memberships, and audits.
A customer therefore holds exactly one membership per scheme.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Mapping
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from retainx.core.auth_context import AuthContext
from retainx.core.authz import AccessGuard, Permission
from retainx.core.exceptions import NotFoundError
from retainx.core.time import Clock
from retainx.domain.entities import SegmentMembership
from retainx.domain.enums import RfmSegment, SegmentScheme, ValueTier
from retainx.domain.interfaces.repositories import (
    CustomerRepository,
    FeatureSnapshotRepository,
    SegmentMembershipRepository,
    SegmentRepository,
)
from retainx.domain.interfaces.uow import UnitOfWorkFactory
from retainx.features.audit.actions import AuditAction
from retainx.features.audit.service import AuditWriter
from retainx.features.segmentation import clustering, rfm, value
from retainx.features.segmentation.schemas import (
    CustomerSegmentsDTO,
    SegmentDTO,
    SegmentRunResultDTO,
    SegmentSchemeStatsDTO,
    SegmentStatDTO,
)

SnapshotRepoFactory = Callable[[Session], FeatureSnapshotRepository]
SegmentRepoFactory = Callable[[Session], SegmentRepository]
MembershipRepoFactory = Callable[[Session], SegmentMembershipRepository]
CustomerRepoFactory = Callable[[Session], CustomerRepository]

_RFM_DESCRIPTIONS: dict[RfmSegment, str] = {
    RfmSegment.CHAMPIONS: "Recent, frequent, high-value buyers",
    RfmSegment.LOYAL: "Buy regularly and recently",
    RfmSegment.POTENTIAL_LOYALIST: "Recent buyers with growing frequency",
    RfmSegment.NEW_CUSTOMER: "Very recent first purchase",
    RfmSegment.PROMISING: "Recent buyers, low frequency so far",
    RfmSegment.NEEDS_ATTENTION: "Average recency and frequency; at a crossroads",
    RfmSegment.AT_RISK: "Were frequent buyers, now lapsing",
    RfmSegment.CANT_LOSE: "Former best customers who have gone quiet",
    RfmSegment.HIBERNATING: "Low recency and frequency",
    RfmSegment.LOST: "Long inactive",
}

_VALUE_DESCRIPTIONS: dict[ValueTier, str] = {
    ValueTier.PLATINUM: "Top 25% by annual value",
    ValueTier.GOLD: "Upper-middle value",
    ValueTier.SILVER: "Lower-middle value",
    ValueTier.BRONZE: "Bottom 25% by annual value",
}


class SegmentationService:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        snapshots: SnapshotRepoFactory,
        segments: SegmentRepoFactory,
        memberships: MembershipRepoFactory,
        customers: CustomerRepoFactory,
        audit: AuditWriter,
        guard: AccessGuard,
        clock: Clock,
    ) -> None:
        self._uow_factory = uow_factory
        self._snapshots = snapshots
        self._segments = segments
        self._memberships = memberships
        self._customers = customers
        self._audit = audit
        self._guard = guard
        self._clock = clock

    # --- Runs ----------------------------------------------------------------

    def run_rfm(self, ctx: AuthContext) -> SegmentRunResultDTO:
        self._guard.require(ctx, Permission.SEGMENT_COMPUTE)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            latest = self._snapshots(uow.session).latest_per_customer(ctx.org_id)
            assignments: dict[UUID, str] = {}
            profiles: dict[str, dict[str, Any]] = {}
            for customer_id, features in latest:
                result = rfm.classify(features)
                name = result.segment.value
                assignments[customer_id] = name
                profiles[name] = {
                    "description": _RFM_DESCRIPTIONS[result.segment],
                    "criteria": "R/F score grid",
                }
            descriptions = {seg.value: _RFM_DESCRIPTIONS[seg] for seg in RfmSegment}
            count = self._replace_scheme(
                uow.session, ctx.org_id, SegmentScheme.RFM, assignments, descriptions, profiles
            )
            self._record(uow.session, ctx, SegmentScheme.RFM, count, len(profiles))
            uow.commit()
            return SegmentRunResultDTO(
                scheme=SegmentScheme.RFM, customers_assigned=count, segments=len(profiles)
            )

    def run_value_tiers(self, ctx: AuthContext) -> SegmentRunResultDTO:
        self._guard.require(ctx, Permission.SEGMENT_COMPUTE)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            latest = self._snapshots(uow.session).latest_per_customer(ctx.org_id)
            tier_assignments = value.assign_tiers(latest)

            assignments: dict[UUID, str] = {}
            bounds: dict[str, list[float]] = defaultdict(list)
            for item in tier_assignments:
                assignments[item.customer_id] = item.tier.value
                bounds[item.tier.value].append(item.value_metric)
            profiles = {
                name: {
                    "description": _VALUE_DESCRIPTIONS[ValueTier(name)],
                    "min_value": min(values),
                    "max_value": max(values),
                }
                for name, values in bounds.items()
            }
            descriptions = {tier.value: _VALUE_DESCRIPTIONS[tier] for tier in ValueTier}
            count = self._replace_scheme(
                uow.session, ctx.org_id, SegmentScheme.VALUE, assignments, descriptions, profiles
            )
            self._record(uow.session, ctx, SegmentScheme.VALUE, count, len(profiles))
            uow.commit()
            return SegmentRunResultDTO(
                scheme=SegmentScheme.VALUE, customers_assigned=count, segments=len(profiles)
            )

    def run_clustering(self, ctx: AuthContext) -> SegmentRunResultDTO:
        self._guard.require(ctx, Permission.SEGMENT_COMPUTE)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            latest = self._snapshots(uow.session).latest_per_customer(ctx.org_id)
            result = clustering.cluster(latest)

            index_to_name = {p.index: p.name for p in result.profiles}
            assignments = {
                customer_id: index_to_name[index] for customer_id, index in result.assignments
            }
            descriptions = {p.name: p.description for p in result.profiles}
            profiles = {
                p.name: {
                    "description": p.description,
                    "size": p.size,
                    "silhouette": result.silhouette,
                    "feature_means": p.feature_means,
                }
                for p in result.profiles
            }
            count = self._replace_scheme(
                uow.session,
                ctx.org_id,
                SegmentScheme.BEHAVIORAL,
                assignments,
                descriptions,
                profiles,
            )
            self._record(uow.session, ctx, SegmentScheme.BEHAVIORAL, count, len(profiles))
            uow.commit()
            return SegmentRunResultDTO(
                scheme=SegmentScheme.BEHAVIORAL,
                customers_assigned=count,
                segments=len(profiles),
            )

    # --- Reads ---------------------------------------------------------------

    def list_segments(self, ctx: AuthContext, scheme: SegmentScheme) -> list[SegmentDTO]:
        self._guard.require(ctx, Permission.SEGMENT_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            return [
                SegmentDTO.from_entity(s)
                for s in self._segments(uow.session).list_by_scheme(ctx.org_id, scheme)
            ]

    def get_scheme_stats(self, ctx: AuthContext, scheme: SegmentScheme) -> SegmentSchemeStatsDTO:
        self._guard.require(ctx, Permission.SEGMENT_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            segments = self._segments(uow.session).list_by_scheme(ctx.org_id, scheme)
            counts = self._memberships(uow.session).counts_by_scheme(ctx.org_id, scheme)
            stats = tuple(
                SegmentStatDTO(
                    name=s.name,
                    description=s.description,
                    customer_count=counts.get(s.name, 0),
                )
                for s in segments
            )
            return SegmentSchemeStatsDTO(
                scheme=scheme,
                total_customers=sum(counts.values()),
                segments=stats,
            )

    def get_customer_segments(self, ctx: AuthContext, customer_id: UUID) -> CustomerSegmentsDTO:
        self._guard.require(ctx, Permission.SEGMENT_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            if self._customers(uow.session).get(ctx.org_id, customer_id) is None:
                raise NotFoundError("Customer", str(customer_id))
            segments = self._memberships(uow.session).segments_for_customer(ctx.org_id, customer_id)
            return CustomerSegmentsDTO(
                customer_id=customer_id,
                segments=tuple(SegmentDTO.from_entity(s) for s in segments),
            )

    # --- Internals -----------------------------------------------------------

    def _replace_scheme(
        self,
        session: Session,
        org_id: UUID,
        scheme: SegmentScheme,
        assignments: Mapping[UUID, str],
        descriptions: Mapping[str, str],
        profiles: Mapping[str, dict[str, Any]],
    ) -> int:
        segments = self._segments(session)
        # Upsert every segment that has at least one member this run.
        name_to_id: dict[str, UUID] = {}
        for name in {*assignments.values(), *profiles}:
            segment = segments.upsert(
                org_id,
                scheme,
                name,
                descriptions.get(name),
                profiles.get(name, {}),
            )
            name_to_id[name] = segment.id

        memberships = self._memberships(session)
        memberships.delete_scheme(org_id, scheme)
        now = self._clock.now()
        for customer_id, name in assignments.items():
            memberships.add(
                SegmentMembership(
                    id=uuid4(),
                    org_id=org_id,
                    customer_id=customer_id,
                    segment_id=name_to_id[name],
                    assigned_at=now,
                )
            )
        return len(assignments)

    def _record(
        self,
        session: Session,
        ctx: AuthContext,
        scheme: SegmentScheme,
        assigned: int,
        segments: int,
    ) -> None:
        self._audit.record_in(
            session,
            org_id=ctx.org_id,
            actor_id=ctx.user_id,
            action=AuditAction.SEGMENTS_COMPUTED,
            detail={"scheme": scheme.value, "assigned": assigned, "segments": segments},
        )
