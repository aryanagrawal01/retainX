"""Shared segment-membership lookup: a customer's value tier.

Used by both recommendation scoring (M10) and campaign closed-loop updates
(M11) to key ``action_effectiveness`` rows — a single source of truth rather
than two copies of the same "walk memberships for the VALUE scheme" loop.
"""

from __future__ import annotations

from uuid import UUID

from retainx.domain.enums import SegmentScheme
from retainx.domain.interfaces.repositories import SegmentMembershipRepository


def customer_value_tier(
    memberships: SegmentMembershipRepository, org_id: UUID, customer_id: UUID
) -> str | None:
    for segment in memberships.segments_for_customer(org_id, customer_id):
        if segment.scheme is SegmentScheme.VALUE:
            return segment.name
    return None
