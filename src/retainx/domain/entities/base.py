"""Declarative base and shared ORM mixins.

The naming convention makes every constraint/index name deterministic, so
Alembic migrations are stable across autogeneration runs.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, MetaData, Uuid, func
from sqlalchemy.orm import DeclarativeBase, Mapped, declared_attr, mapped_column

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Root declarative base for all RetainX entities."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class OrgScopedMixin:
    """``org_id`` on every tenant-owned table.

    Isolation layer 2 relies on this column: ``OrgScopedRepository`` refuses
    to build a query without it (ARCHITECTURE.md section 14.2).
    """

    @declared_attr
    def org_id(cls) -> Mapped[uuid.UUID]:  # noqa: N805  # SQLAlchemy declared_attr receives cls
        return mapped_column(Uuid, ForeignKey("organizations.id"), nullable=False, index=True)


class TimestampMixin:
    """``created_at``/``updated_at`` on every table (ARCHITECTURE.md section 9).

    Both are server-side defaults so timestamps are consistent regardless of
    which process wrote the row.
    """

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
