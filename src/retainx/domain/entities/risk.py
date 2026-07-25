"""Revenue-at-risk entity (ARCHITECTURE.md section 9.4, FR-RAR)."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import JSON, DateTime, Index, Numeric, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from retainx.domain.entities.base import Base, OrgScopedMixin, TimestampMixin

JSON_VARIANT = JSON().with_variant(JSONB, "postgresql")


class RevenueRiskSnapshot(OrgScopedMixin, TimestampMixin, Base):
    """One org-wide revenue-at-risk computation, kept for trend reporting.

    ``breakdown`` holds every dimension computed for this run (region,
    product, segment, risk band) so a snapshot is a complete, self-contained
    record — the dashboard trend and drill-downs never recompute history.
    """

    __tablename__ = "revenue_risk_snapshots"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    mrr_at_risk: Mapped[Decimal] = mapped_column(Numeric(16, 2), nullable=False)
    arr_at_risk: Mapped[Decimal] = mapped_column(Numeric(16, 2), nullable=False)
    breakdown: Mapped[dict[str, Any]] = mapped_column(JSON_VARIANT, nullable=False, default=dict)

    __table_args__ = (Index("ix_revenue_risk_snapshots_org_time", "org_id", "computed_at"),)
