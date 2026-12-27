"""Customer segmentation: segments and memberships.

Adds ``segments`` and ``segment_memberships`` with the standard ENABLE + FORCE
RLS org-isolation policy (ADR-0003/0004).

Revision ID: 0006
Revises: 0005
"""

from __future__ import annotations

from datetime import datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

_JSON = sa.JSON().with_variant(postgresql.JSONB, "postgresql")
_ORG_PREDICATE = "org_id = nullif(current_setting('app.current_org', true), '')::uuid"
_RLS_TABLES = ("segments", "segment_memberships")


def _timestamps() -> tuple[sa.Column[datetime], sa.Column[datetime]]:
    return (
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )


def upgrade() -> None:
    op.create_table(
        "segments",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column(
            "scheme",
            sa.Enum(
                "rfm",
                "value",
                "behavioral",
                name="segment_scheme",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=False,
        ),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("profile", _JSON, nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name="fk_segments_org_id_organizations"
        ),
        sa.UniqueConstraint("org_id", "scheme", "name", name="uq_segments_org_scheme_name"),
    )
    op.create_index("ix_segments_org_id", "segments", ["org_id"])

    op.create_table(
        "segment_memberships",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("segment_id", sa.Uuid(), nullable=False),
        sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name="fk_segment_memberships_org_id_organizations"
        ),
        sa.ForeignKeyConstraint(
            ["segment_id"], ["segments.id"], name="fk_segment_memberships_segment_id_segments"
        ),
        sa.UniqueConstraint(
            "org_id",
            "customer_id",
            "segment_id",
            name="uq_segment_memberships_org_cust_segment",
        ),
    )
    op.create_index("ix_segment_memberships_org_id", "segment_memberships", ["org_id"])
    op.create_index(
        "ix_segment_memberships_org_customer",
        "segment_memberships",
        ["org_id", "customer_id"],
    )
    op.create_index(
        "ix_segment_memberships_org_segment",
        "segment_memberships",
        ["org_id", "segment_id"],
    )

    for table in _RLS_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY org_isolation ON {table} "
            f"USING ({_ORG_PREDICATE}) WITH CHECK ({_ORG_PREDICATE})"
        )


def downgrade() -> None:
    for table in _RLS_TABLES:
        op.execute(f"DROP POLICY IF EXISTS org_isolation ON {table}")
    op.drop_table("segment_memberships")
    op.drop_table("segments")
