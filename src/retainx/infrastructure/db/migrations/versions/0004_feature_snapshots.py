"""Feature snapshots: versioned, timestamped model inputs per customer.

Adds ``feature_snapshots`` with the same RLS pattern as the other business
tables (ENABLE + FORCE + fail-closed org-isolation policy on the
``app.current_org`` GUC; see ADR-0003/0004).

Revision ID: 0004
Revises: 0003
"""

from __future__ import annotations

from datetime import datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

_JSON = sa.JSON().with_variant(postgresql.JSONB, "postgresql")
_ORG_PREDICATE = "org_id = nullif(current_setting('app.current_org', true), '')::uuid"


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
        "feature_snapshots",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("feature_set_version", sa.String(20), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("features", _JSON, nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name="fk_feature_snapshots_org_id_organizations"
        ),
    )
    op.create_index("ix_feature_snapshots_org_id", "feature_snapshots", ["org_id"])
    op.create_index(
        "ix_feature_snapshots_org_cust_time",
        "feature_snapshots",
        ["org_id", "customer_id", "computed_at"],
    )

    op.execute("ALTER TABLE feature_snapshots ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE feature_snapshots FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY org_isolation ON feature_snapshots "
        f"USING ({_ORG_PREDICATE}) WITH CHECK ({_ORG_PREDICATE})"
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS org_isolation ON feature_snapshots")
    op.drop_table("feature_snapshots")
