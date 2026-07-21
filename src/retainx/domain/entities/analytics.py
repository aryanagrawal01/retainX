"""Analytics entities: feature snapshots (ARCHITECTURE.md section 9.4)."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import JSON, DateTime, Enum, Index, Numeric, String, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from retainx.domain.entities.base import Base, OrgScopedMixin, TimestampMixin
from retainx.domain.enums import HealthBand

JSON_VARIANT = JSON().with_variant(JSONB, "postgresql")

HEALTH_BAND_ENUM = Enum(
    HealthBand,
    name="health_band",
    native_enum=False,
    create_constraint=True,
    length=20,
    values_callable=lambda enum: [member.value for member in enum],
)


class FeatureSnapshot(OrgScopedMixin, TimestampMixin, Base):
    """A versioned, timestamped set of computed features for one customer.

    Immutable once written; a new run inserts new rows rather than updating
    existing ones, so feature history is preserved for reproducibility
    (FR-FE-02).
    """

    __tablename__ = "feature_snapshots"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    customer_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    feature_set_version: Mapped[str] = mapped_column(String(20), nullable=False)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    features: Mapped[dict[str, Any]] = mapped_column(JSON_VARIANT, nullable=False, default=dict)

    __table_args__ = (
        Index("ix_feature_snapshots_org_cust_time", "org_id", "customer_id", "computed_at"),
    )


class HealthScore(OrgScopedMixin, TimestampMixin, Base):
    """A composite customer health score with its per-pillar breakdown.

    Immutable; each run inserts new rows so the health trend is preserved
    (FR-CH-04).
    """

    __tablename__ = "health_scores"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    customer_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    score: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    band: Mapped[HealthBand] = mapped_column(HEALTH_BAND_ENUM, nullable=False)
    pillar_breakdown: Mapped[dict[str, Any]] = mapped_column(
        JSON_VARIANT, nullable=False, default=dict
    )

    __table_args__ = (
        Index("ix_health_scores_org_cust_time", "org_id", "customer_id", "computed_at"),
    )
