"""Import job and data profile entities (ARCHITECTURE.md section 9.3)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Enum, ForeignKey, Index, Integer, String, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from retainx.domain.entities.base import Base, OrgScopedMixin, TimestampMixin
from retainx.domain.enums import ImportEntityType, ImportJobStatus

JSON_VARIANT = JSON().with_variant(JSONB, "postgresql")

ENTITY_TYPE_ENUM = Enum(
    ImportEntityType,
    name="import_entity_type",
    native_enum=False,
    create_constraint=True,
    length=30,
    values_callable=lambda enum: [member.value for member in enum],
)

JOB_STATUS_ENUM = Enum(
    ImportJobStatus,
    name="import_job_status",
    native_enum=False,
    create_constraint=True,
    length=30,
    values_callable=lambda enum: [member.value for member in enum],
)


class ImportJob(OrgScopedMixin, TimestampMixin, Base):
    __tablename__ = "import_jobs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    created_by: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False)
    entity_type: Mapped[ImportEntityType] = mapped_column(ENTITY_TYPE_ENUM, nullable=False)
    file_name: Mapped[str] = mapped_column(String(300), nullable=False)
    file_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    stored_path: Mapped[str] = mapped_column(String(500), nullable=False)
    status: Mapped[ImportJobStatus] = mapped_column(
        JOB_STATUS_ENUM, nullable=False, default=ImportJobStatus.PENDING
    )
    total_rows: Mapped[int | None] = mapped_column(Integer)
    valid_rows: Mapped[int | None] = mapped_column(Integer)
    invalid_rows: Mapped[int | None] = mapped_column(Integer)
    column_mapping: Mapped[dict[str, Any]] = mapped_column(
        JSON_VARIANT, nullable=False, default=dict
    )
    error_report_path: Mapped[str | None] = mapped_column(String(500))
    # Short human-readable summary shown in the UI when a job fails outright.
    message: Mapped[str | None] = mapped_column(String(500))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (Index("ix_import_jobs_org_created", "org_id", "created_at"),)


class DataProfile(OrgScopedMixin, TimestampMixin, Base):
    __tablename__ = "data_profiles"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    import_job_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("import_jobs.id"), nullable=False
    )
    # Full serialized profile: per-column stats, health score, drift metrics.
    profile: Mapped[dict[str, Any]] = mapped_column(JSON_VARIANT, nullable=False, default=dict)
