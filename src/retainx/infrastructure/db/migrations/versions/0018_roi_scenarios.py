"""ROI scenarios (M12, ADR-0013).

Adds ``roi_scenarios`` with the standard ENABLE + FORCE RLS org-isolation
policy (ADR-0003/0004). ``inputs``/``results`` are opaque JSONB snapshots —
a scenario is a saved point-in-time record, not a live query.

Revision ID: 0018
Revises: 0017
"""

from __future__ import annotations

from datetime import datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0018"
down_revision = "0017"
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
        "roi_scenarios",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("inputs", _JSON, nullable=False),
        sa.Column("results", _JSON, nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name="fk_roi_scenarios_org_id_organizations"
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name="fk_roi_scenarios_created_by_users"
        ),
    )
    op.create_index("ix_roi_scenarios_org_id", "roi_scenarios", ["org_id"])

    op.execute("ALTER TABLE roi_scenarios ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE roi_scenarios FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY org_isolation ON roi_scenarios "
        f"USING ({_ORG_PREDICATE}) WITH CHECK ({_ORG_PREDICATE})"
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS org_isolation ON roi_scenarios")
    op.drop_table("roi_scenarios")
