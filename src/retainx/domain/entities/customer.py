"""Customer aggregate root (ARCHITECTURE.md section 9.2)."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import JSON, Date, Enum, Index, Numeric, String, UniqueConstraint, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from retainx.domain.entities.base import Base, OrgScopedMixin, TimestampMixin
from retainx.domain.enums import CustomerStatus

# JSONB on PostgreSQL; plain JSON elsewhere keeps the entity importable in
# non-PG tooling. Only PostgreSQL is supported in deployment.
JSON_VARIANT = JSON().with_variant(JSONB, "postgresql")

STATUS_ENUM = Enum(
    CustomerStatus,
    name="customer_status",
    native_enum=False,
    create_constraint=True,
    length=20,
    values_callable=lambda enum: [member.value for member in enum],
)


class Customer(OrgScopedMixin, TimestampMixin, Base):
    __tablename__ = "customers"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    external_customer_id: Mapped[str] = mapped_column(String(100), nullable=False)
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    email: Mapped[str | None] = mapped_column(String(320))
    phone: Mapped[str | None] = mapped_column(String(50))
    region: Mapped[str | None] = mapped_column(String(100))
    country: Mapped[str | None] = mapped_column(String(100))
    product: Mapped[str | None] = mapped_column(String(150))
    plan: Mapped[str | None] = mapped_column(String(100))
    signup_date: Mapped[date | None] = mapped_column(Date)
    mrr: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0"))
    contract_end_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[CustomerStatus] = mapped_column(
        STATUS_ENUM, nullable=False, default=CustomerStatus.ACTIVE
    )
    churned_at: Mapped[date | None] = mapped_column(Date)
    # Mapped source columns that are not part of the canonical schema.
    attributes: Mapped[dict[str, Any]] = mapped_column(JSON_VARIANT, nullable=False, default=dict)

    __table_args__ = (
        UniqueConstraint("org_id", "external_customer_id", name="uq_customers_org_external_id"),
        Index("ix_customers_org_status", "org_id", "status"),
        Index("ix_customers_org_region", "org_id", "region"),
    )
