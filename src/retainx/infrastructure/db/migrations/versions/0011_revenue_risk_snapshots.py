"""Revenue-at-risk snapshots (M9, ADR-0010).

Adds ``revenue_risk_snapshots`` with the standard ENABLE + FORCE RLS
org-isolation policy (ADR-0003/0004). Append-only trend history; ``breakdown``
holds every dimension computed for a run (region/product/segment/band) so a
snapshot is a complete, self-contained record.

Revision ID: 0011
Revises: 0010
"""

from __future__ import annotations

from datetime import datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0011"
down_revision = "0010"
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
        "revenue_risk_snapshots",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("mrr_at_risk", sa.Numeric(16, 2), nullable=False),
        sa.Column("arr_at_risk", sa.Numeric(16, 2), nullable=False),
        sa.Column("breakdown", _JSON, nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name="fk_revenue_risk_snapshots_org_id_organizations",
        ),
    )
    op.create_index("ix_revenue_risk_snapshots_org_id", "revenue_risk_snapshots", ["org_id"])
    op.create_index(
        "ix_revenue_risk_snapshots_org_time",
        "revenue_risk_snapshots",
        ["org_id", "computed_at"],
    )

    op.execute("ALTER TABLE revenue_risk_snapshots ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE revenue_risk_snapshots FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY org_isolation ON revenue_risk_snapshots "
        f"USING ({_ORG_PREDICATE}) WITH CHECK ({_ORG_PREDICATE})"
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS org_isolation ON revenue_risk_snapshots")
    op.drop_table("revenue_risk_snapshots")
