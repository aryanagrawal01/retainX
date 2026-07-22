"""Machine-learning model registry entity (ARCHITECTURE.md section 9.4).

One row per trained model version. Artifacts (the serialized fitted pipeline)
live on the org-partitioned file store; this table holds only the metadata,
metrics, and the store-relative ``artifact_path`` pointing at the artifact —
so the database never holds absolute host paths and models stay portable.
"""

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
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from retainx.domain.entities.base import Base, OrgScopedMixin, TimestampMixin
from retainx.domain.enums import ModelStatus, ModelType

JSON_VARIANT = JSON().with_variant(JSONB, "postgresql")

MODEL_TYPE_ENUM = Enum(
    ModelType,
    name="ml_model_type",
    native_enum=False,
    create_constraint=True,
    length=20,
    values_callable=lambda enum: [member.value for member in enum],
)

MODEL_STATUS_ENUM = Enum(
    ModelStatus,
    name="ml_model_status",
    native_enum=False,
    create_constraint=True,
    length=20,
    values_callable=lambda enum: [member.value for member in enum],
)


class MlModel(OrgScopedMixin, TimestampMixin, Base):
    """A versioned, evaluated model in the registry.

    ``UNIQUE (org, model_type, version)`` makes versions monotonic per type,
    and a partial unique index (migration 0007) enforces at most one
    ``production`` model per (org, model_type) — the exactly-one-production
    guarantee (ARCHITECTURE.md section 15.4).
    """

    __tablename__ = "ml_models"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    model_type: Mapped[ModelType] = mapped_column(MODEL_TYPE_ENUM, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    algorithm: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[ModelStatus] = mapped_column(
        MODEL_STATUS_ENUM, nullable=False, default=ModelStatus.STAGING
    )
    feature_set_version: Mapped[str] = mapped_column(String(20), nullable=False)
    hyperparameters: Mapped[dict[str, Any]] = mapped_column(
        JSON_VARIANT, nullable=False, default=dict
    )
    metrics: Mapped[dict[str, Any]] = mapped_column(JSON_VARIANT, nullable=False, default=dict)
    training_rows: Mapped[int] = mapped_column(Integer, nullable=False)
    training_data_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    artifact_path: Mapped[str] = mapped_column(String(500), nullable=False)
    trained_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id"))
    trained_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        UniqueConstraint("org_id", "model_type", "version", name="uq_ml_models_org_type_version"),
        Index("ix_ml_models_org_type_status", "org_id", "model_type", "status"),
        # Exactly one production model per (org, model_type). Mirrors migration
        # 0007; declared here so Base.metadata fully describes the schema.
        Index(
            "uq_ml_models_one_production",
            "org_id",
            "model_type",
            unique=True,
            postgresql_where=text("status = 'production'"),
        ),
    )
