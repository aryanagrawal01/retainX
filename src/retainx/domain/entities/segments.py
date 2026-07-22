"""Segmentation entities: segments and memberships (ARCHITECTURE.md section 9.4)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from retainx.domain.entities.base import Base, OrgScopedMixin, TimestampMixin
from retainx.domain.enums import SegmentScheme

JSON_VARIANT = JSON().with_variant(JSONB, "postgresql")

SCHEME_ENUM = Enum(
    SegmentScheme,
    name="segment_scheme",
    native_enum=False,
    create_constraint=True,
    length=20,
    values_callable=lambda enum: [member.value for member in enum],
)


class Segment(OrgScopedMixin, TimestampMixin, Base):
    """A named segment within a scheme (e.g. RFM "Champions", value "Platinum",
    behavioral "Cluster 3"). Unique per (org, scheme, name)."""

    __tablename__ = "segments"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    scheme: Mapped[SegmentScheme] = mapped_column(SCHEME_ENUM, nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    # Cluster centroids, tier bounds, or RFM criteria — human-readable profile.
    profile: Mapped[dict[str, Any]] = mapped_column(JSON_VARIANT, nullable=False, default=dict)

    __table_args__ = (
        UniqueConstraint("org_id", "scheme", "name", name="uq_segments_org_scheme_name"),
    )


class SegmentMembership(OrgScopedMixin, TimestampMixin, Base):
    """A customer's membership in a segment. A customer holds at most one
    membership per scheme (enforced by the service replacing a scheme's
    memberships on each run)."""

    __tablename__ = "segment_memberships"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    customer_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    segment_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("segments.id"), nullable=False)
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "org_id", "customer_id", "segment_id", name="uq_segment_memberships_org_cust_segment"
        ),
        Index("ix_segment_memberships_org_customer", "org_id", "customer_id"),
        Index("ix_segment_memberships_org_segment", "org_id", "segment_id"),
    )
