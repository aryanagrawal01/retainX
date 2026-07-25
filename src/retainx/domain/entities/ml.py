"""Machine-learning model registry entity (ARCHITECTURE.md section 9.4).

One row per trained model version. Artifacts (the serialized fitted pipeline)
live on the org-partitioned file store; this table holds only the metadata,
metrics, and the store-relative ``artifact_path`` pointing at the artifact —
so the database never holds absolute host paths and models stay portable.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from retainx.domain.entities.base import Base, OrgScopedMixin, TimestampMixin
from retainx.domain.enums import ModelStatus, ModelType, RiskBand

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

RISK_BAND_ENUM = Enum(
    RiskBand,
    name="risk_band",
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


class ChurnPrediction(OrgScopedMixin, TimestampMixin, Base):
    """A single churn scoring result for one customer (FR-CP-02).

    Immutable and append-only: each scoring run inserts new rows so the
    prediction history is preserved (never overwritten). Model version and
    feature-set version are denormalized onto the row so every prediction is a
    self-describing, reproducible record of exactly what produced it.

    ``confidence``, ``shap_values``, and ``reason_codes`` are added by M9
    (root cause, ADR-0009/ADR-0010) via the incremental-column pattern
    (ADR-0006): nullable with safe defaults, so the M8 rows this table already
    holds remain valid without a backfill.
    """

    __tablename__ = "churn_predictions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    customer_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    model_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("ml_models.id"), nullable=False)
    model_version: Mapped[int] = mapped_column(Integer, nullable=False)
    feature_set_version: Mapped[str] = mapped_column(String(20), nullable=False)
    feature_snapshot_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    # Groups every prediction produced by one batch scoring run.
    scoring_run_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    predicted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    probability: Mapped[Decimal] = mapped_column(Numeric(6, 5), nullable=False)
    predicted_churn: Mapped[bool] = mapped_column(Boolean, nullable=False)
    risk_band: Mapped[RiskBand] = mapped_column(RISK_BAND_ENUM, nullable=False)
    prediction_metadata: Mapped[dict[str, Any]] = mapped_column(
        JSON_VARIANT, nullable=False, default=dict
    )
    # M9 (root cause, FR-RCA/FR-CP-03/04): calibration-support x
    # feature-completeness confidence, top-N signed SHAP-style contributions,
    # and the reason codes they map to via the taxonomy.
    confidence: Mapped[Decimal] = mapped_column(Numeric(6, 5), nullable=False, default=Decimal("0"))
    shap_values: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON_VARIANT, nullable=False, default=list
    )
    reason_codes: Mapped[list[str]] = mapped_column(JSON_VARIANT, nullable=False, default=list)

    __table_args__ = (
        Index(
            "ix_churn_predictions_org_cust_time",
            "org_id",
            "customer_id",
            "predicted_at",
        ),
        Index(
            "ix_churn_predictions_org_band_time",
            "org_id",
            "risk_band",
            "predicted_at",
        ),
    )


CLV_METHOD_ENUM = Enum(
    "model",
    "heuristic",
    name="clv_method",
    native_enum=False,
    create_constraint=True,
    length=20,
)


class ClvPrediction(OrgScopedMixin, TimestampMixin, Base):
    """A single customer-lifetime-value estimate for one customer (FR-CLV).

    Append-only like :class:`ChurnPrediction`. ``model_id`` is ``NULL`` when
    ``method == 'heuristic'`` (cold start — no production CLV model yet);
    ``retention_value`` (CLV x churn probability) is the ranking currency used
    across the rest of the decision surface (ARCHITECTURE.md section 15.6).
    """

    __tablename__ = "clv_predictions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    customer_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    model_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("ml_models.id"))
    predicted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expected_revenue_12m: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    expected_revenue_24m: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    expected_profit_12m: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    expected_lifespan_months: Mapped[Decimal] = mapped_column(Numeric(6, 1), nullable=False)
    retention_value: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    method: Mapped[str] = mapped_column(CLV_METHOD_ENUM, nullable=False)

    __table_args__ = (
        Index(
            "ix_clv_predictions_org_cust_time",
            "org_id",
            "customer_id",
            "predicted_at",
        ),
        Index(
            "ix_clv_predictions_org_retention_value",
            "org_id",
            "retention_value",
        ),
    )
