"""Platform entities: audit log (ARCHITECTURE.md section 9.6)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    DateTime,
    Identity,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from retainx.domain.entities.base import Base, OrgScopedMixin, TimestampMixin

# JSONB on PostgreSQL; plain JSON elsewhere keeps the entity importable in
# non-PG tooling. Only PostgreSQL is supported in deployment.
JSON_VARIANT = JSON().with_variant(JSONB, "postgresql")


class AuditLog(OrgScopedMixin, Base):
    """Append-only. The application has no update/delete path for this table,
    and M2's migration revokes UPDATE/DELETE at the database level where the
    connected role permits it (section 17.5).
    """

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)  # NULL for system actions
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    entity_type: Mapped[str | None] = mapped_column(String(50))
    entity_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    detail: Mapped[dict[str, Any]] = mapped_column(JSON_VARIANT, nullable=False, default=dict)
    ip_address: Mapped[str | None] = mapped_column(String(45))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (Index("ix_audit_logs_org_occurred", "org_id", "occurred_at"),)


class OrgSettings(OrgScopedMixin, TimestampMixin, Base):
    """Per-organization tunable analytics configuration (FR-SET-01).

    One row per org. M5 uses the health fields; later milestones add columns
    for their own tunables (risk bands in M7, discount caps in M9, ADR-0006).
    """

    __tablename__ = "org_settings"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    # health_weights: {pillar -> weight}; health_thresholds: {band -> lower bound}.
    health_weights: Mapped[dict[str, Any]] = mapped_column(
        JSON_VARIANT, nullable=False, default=dict
    )
    health_thresholds: Mapped[dict[str, Any]] = mapped_column(
        JSON_VARIANT, nullable=False, default=dict
    )
    observation_window_days: Mapped[int] = mapped_column(Integer, nullable=False, default=90)

    __table_args__ = (UniqueConstraint("org_id", name="uq_org_settings_org"),)
