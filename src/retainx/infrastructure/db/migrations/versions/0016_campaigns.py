"""Campaigns (M11, ADR-0012).

Adds ``campaigns`` with the standard ENABLE + FORCE RLS org-isolation policy
(ADR-0003/0004). ``simulation_id`` (provenance back to a saved ROI scenario)
is deferred to M12's migration — ``roi_scenarios`` does not exist yet
(incremental-column pattern, ADR-0006).

Revision ID: 0016
Revises: 0015
"""

from __future__ import annotations

from datetime import datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0016"
down_revision = "0015"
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
        "campaigns",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("objective", sa.Text(), nullable=True),
        sa.Column("action_id", sa.Uuid(), nullable=False),
        sa.Column("action_params", _JSON, nullable=False),
        sa.Column("cohort_filter", _JSON, nullable=False),
        sa.Column("budget", sa.Numeric(14, 2), nullable=False),
        sa.Column("cost_per_customer", sa.Numeric(12, 2), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "draft",
                "pending_approval",
                "approved",
                "rejected",
                "active",
                "completed",
                "cancelled",
                "archived",
                name="campaign_status",
                native_enum=False,
                create_constraint=True,
                length=30,
            ),
            nullable=False,
        ),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("approver_id", sa.Uuid(), nullable=True),
        sa.Column("approval_note", sa.Text(), nullable=True),
        sa.Column("starts_at", sa.Date(), nullable=True),
        sa.Column("ends_at", sa.Date(), nullable=True),
        sa.Column("observation_window_days", sa.Integer(), nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name="fk_campaigns_org_id_organizations"
        ),
        sa.ForeignKeyConstraint(
            ["action_id"], ["action_catalog.id"], name="fk_campaigns_action_id_action_catalog"
        ),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], name="fk_campaigns_owner_id_users"),
        sa.ForeignKeyConstraint(
            ["approver_id"], ["users.id"], name="fk_campaigns_approver_id_users"
        ),
    )
    op.create_index("ix_campaigns_org_id", "campaigns", ["org_id"])
    op.create_index("ix_campaigns_org_status", "campaigns", ["org_id", "status"])

    op.execute("ALTER TABLE campaigns ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE campaigns FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY org_isolation ON campaigns "
        f"USING ({_ORG_PREDICATE}) WITH CHECK ({_ORG_PREDICATE})"
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS org_isolation ON campaigns")
    op.drop_table("campaigns")
