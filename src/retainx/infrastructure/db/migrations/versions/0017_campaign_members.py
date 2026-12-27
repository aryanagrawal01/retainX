"""Campaign members (M11, ADR-0012).

Adds ``campaign_members`` with the standard ENABLE + FORCE RLS org-isolation
policy (ADR-0003/0004). Baselines are frozen at activation and never change
(FR-CLL-02 measures realized lift against them).

Revision ID: 0017
Revises: 0016
"""

from __future__ import annotations

from datetime import datetime

import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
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
        "campaign_members",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("campaign_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("baseline_churn_prob", sa.Numeric(6, 5), nullable=False),
        sa.Column("baseline_mrr", sa.Numeric(14, 2), nullable=False),
        sa.Column("contacted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("action_delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "outcome",
            sa.Enum(
                "pending",
                "retained",
                "churned",
                "excluded",
                name="campaign_outcome",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=False,
        ),
        sa.Column("outcome_recorded_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name="fk_campaign_members_org_id_organizations"
        ),
        sa.ForeignKeyConstraint(
            ["campaign_id"], ["campaigns.id"], name="fk_campaign_members_campaign_id_campaigns"
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"], ["customers.id"], name="fk_campaign_members_customer_id_customers"
        ),
        sa.UniqueConstraint(
            "campaign_id", "customer_id", name="uq_campaign_members_campaign_customer"
        ),
    )
    op.create_index("ix_campaign_members_org_id", "campaign_members", ["org_id"])
    op.create_index(
        "ix_campaign_members_org_campaign", "campaign_members", ["org_id", "campaign_id"]
    )

    op.execute("ALTER TABLE campaign_members ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE campaign_members FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY org_isolation ON campaign_members "
        f"USING ({_ORG_PREDICATE}) WITH CHECK ({_ORG_PREDICATE})"
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS org_isolation ON campaign_members")
    op.drop_table("campaign_members")
