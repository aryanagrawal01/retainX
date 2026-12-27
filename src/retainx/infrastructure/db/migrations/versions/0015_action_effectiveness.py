"""Action effectiveness (M10, ADR-0011).

Adds ``action_effectiveness`` with the standard ENABLE + FORCE RLS
org-isolation policy (ADR-0003/0004). Rows are written by the M11 closed
loop (campaign outcomes); M10 only reads from this table, falling back to
the action catalog's default success probability when a row doesn't exist
yet (section 16.2).

Revision ID: 0015
Revises: 0014
"""

from __future__ import annotations

from datetime import datetime

import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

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
        "action_effectiveness",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("action_id", sa.Uuid(), nullable=False),
        sa.Column("segment_scheme", sa.String(20), nullable=True),
        sa.Column("segment_name", sa.String(100), nullable=True),
        sa.Column("risk_band", sa.String(20), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("successes", sa.Integer(), nullable=False),
        sa.Column("success_rate", sa.Numeric(6, 5), nullable=True),
        sa.Column("last_updated_at", sa.DateTime(timezone=True), nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name="fk_action_effectiveness_org_id_organizations"
        ),
        sa.ForeignKeyConstraint(
            ["action_id"],
            ["action_catalog.id"],
            name="fk_action_effectiveness_action_id_action_catalog",
        ),
        sa.UniqueConstraint(
            "org_id",
            "action_id",
            "segment_scheme",
            "segment_name",
            "risk_band",
            name="uq_action_effectiveness_org_action_segment_band",
        ),
    )
    op.create_index("ix_action_effectiveness_org_id", "action_effectiveness", ["org_id"])

    op.execute("ALTER TABLE action_effectiveness ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE action_effectiveness FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY org_isolation ON action_effectiveness "
        f"USING ({_ORG_PREDICATE}) WITH CHECK ({_ORG_PREDICATE})"
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS org_isolation ON action_effectiveness")
    op.drop_table("action_effectiveness")
