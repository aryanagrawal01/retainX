"""Platform entities: audit log, notifications, reports, metrics
(ARCHITECTURE.md section 9.6)."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    DateTime,
    Enum,
    ForeignKey,
    Identity,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from retainx.domain.entities.base import Base, OrgScopedMixin, TimestampMixin
from retainx.domain.enums import ReportType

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


class Notification(OrgScopedMixin, TimestampMixin, Base):
    """One in-app notification for one user (FR-NOT-01).

    ``created_at`` (from ``TimestampMixin``) is the notification's occurred-at
    timestamp used for "most recent first" ordering — the architecture's
    §9.6 schema sketch omits an explicit timestamp column, but every other
    entity in this codebase carries one and the notification center cannot
    sort without it (incremental addition beyond the sketch, ADR-0016).
    """

    __tablename__ = "notifications"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False)
    type: Mapped[str] = mapped_column(String(50), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str | None] = mapped_column(Text)
    link_entity_type: Mapped[str | None] = mapped_column(String(50))
    link_entity_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("ix_notifications_org_user_created", "org_id", "user_id", "created_at"),
    )


class Report(OrgScopedMixin, TimestampMixin, Base):
    """A generated PDF report, stored and listed in the report library
    (FR-REP-01/02/03)."""

    __tablename__ = "reports"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    report_type: Mapped[ReportType] = mapped_column(
        Enum(
            ReportType,
            name="report_type",
            native_enum=False,
            create_constraint=True,
            length=30,
            values_callable=lambda enum: [member.value for member in enum],
        ),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    generated_by: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False)
    parameters: Mapped[dict[str, Any]] = mapped_column(JSON_VARIANT, nullable=False, default=dict)
    data_as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    file_path: Mapped[str] = mapped_column(String(500), nullable=False)

    __table_args__ = (Index("ix_reports_org_created", "org_id", "created_at"),)


class MetricEvent(OrgScopedMixin, Base):
    """One recorded operational event for the admin System Health panel
    (section 24: "in-app metrics module... persisted to a metrics table").
    Append-only; the panel aggregates counts/averages over a window at
    query time rather than maintaining a running counter row."""

    __tablename__ = "metric_events"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    metric_name: Mapped[str] = mapped_column(String(50), nullable=False)
    value: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False, default=Decimal("1"))
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        Index("ix_metric_events_org_name_time", "org_id", "metric_name", "recorded_at"),
    )
