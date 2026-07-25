"""Action-layer entities: catalog, rules, recommendations, effectiveness
(ARCHITECTURE.md section 9.5, FR-REC/FR-BRE)."""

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
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from retainx.domain.entities.base import Base, OrgScopedMixin, TimestampMixin
from retainx.domain.enums import ActionCategory, RecommendationStatus, RuleEffect

JSON_VARIANT = JSON().with_variant(JSONB, "postgresql")


def _enum(python_enum: type, name: str) -> Enum:
    return Enum(
        python_enum,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=20,
        values_callable=lambda enum: [member.value for member in enum],
    )


class ActionCatalog(OrgScopedMixin, TimestampMixin, Base):
    """A retention action an org can recommend (FR-REC-01). Seeded with
    built-in defaults per org (``recommendations/defaults.py``); orgs may
    edit costs/success-prob defaults or add their own via the same table."""

    __tablename__ = "action_catalog"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(50), nullable=False)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    category: Mapped[ActionCategory] = mapped_column(
        _enum(ActionCategory, "action_category"), nullable=False
    )
    default_cost: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    default_success_prob: Mapped[Decimal] = mapped_column(Numeric(6, 5), nullable=False)
    parameters_schema: Mapped[dict[str, Any]] = mapped_column(
        JSON_VARIANT, nullable=False, default=dict
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    __table_args__ = (UniqueConstraint("org_id", "code", name="uq_action_catalog_org_code"),)


class BusinessRule(OrgScopedMixin, TimestampMixin, Base):
    """A declarative org-defined guardrail on recommendations (FR-BRE-01).

    ``conditions`` is a small predicate list (see
    ``business_rules/evaluator.py``); rules are evaluated in ascending
    ``priority`` order (lower runs first) and every match is recorded on the
    recommendation it touched.
    """

    __tablename__ = "business_rules"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    conditions: Mapped[list[dict[str, Any]]] = mapped_column(JSON_VARIANT, nullable=False)
    effect: Mapped[RuleEffect] = mapped_column(_enum(RuleEffect, "rule_effect"), nullable=False)
    effect_params: Mapped[dict[str, Any]] = mapped_column(
        JSON_VARIANT, nullable=False, default=dict
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False)

    __table_args__ = (Index("ix_business_rules_org_active", "org_id", "is_active"),)


class Recommendation(OrgScopedMixin, TimestampMixin, Base):
    """One ranked retention action for one customer (FR-REC-01/02).

    ``churn_prediction_id`` pins exactly which prediction this recommendation
    was generated from — like predictions, the record is self-describing.
    ``applied_rules`` is the audit trail of every business rule that matched
    this candidate during generation (FR-BRE-03).
    """

    __tablename__ = "recommendations"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    customer_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    churn_prediction_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("churn_predictions.id"), nullable=False
    )
    action_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("action_catalog.id"), nullable=False
    )
    rank: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    reason_codes: Mapped[list[str]] = mapped_column(JSON_VARIANT, nullable=False, default=list)
    success_probability: Mapped[Decimal] = mapped_column(Numeric(6, 5), nullable=False)
    estimated_cost: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    expected_value_saved: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    applied_rules: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON_VARIANT, nullable=False, default=list
    )
    status: Mapped[RecommendationStatus] = mapped_column(
        _enum(RecommendationStatus, "recommendation_status"),
        nullable=False,
        default=RecommendationStatus.PROPOSED,
    )
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        Index(
            "ix_recommendations_org_cust_time",
            "org_id",
            "customer_id",
            "generated_at",
        ),
    )


class ActionEffectiveness(OrgScopedMixin, TimestampMixin, Base):
    """Bayesian-smoothed historical success rate for one (action x segment x
    risk band) combination (FR-REC-04, section 16.2).

    Rows only exist once a campaign outcome has updated them (M11's closed
    loop); until then, scoring falls back to the catalog's
    ``default_success_prob`` — the Bayesian prior mean itself.
    """

    __tablename__ = "action_effectiveness"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    action_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("action_catalog.id"), nullable=False
    )
    segment_scheme: Mapped[str | None] = mapped_column(String(20))
    segment_name: Mapped[str | None] = mapped_column(String(100))
    risk_band: Mapped[str | None] = mapped_column(String(20))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    successes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    success_rate: Mapped[Decimal | None] = mapped_column(Numeric(6, 5))
    last_updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "org_id",
            "action_id",
            "segment_scheme",
            "segment_name",
            "risk_band",
            name="uq_action_effectiveness_org_action_segment_band",
        ),
    )
