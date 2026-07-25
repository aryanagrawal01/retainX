"""Business rules (M10, ADR-0011).

Adds ``business_rules`` with the standard ENABLE + FORCE RLS org-isolation
policy (ADR-0003/0004). Seeded with the three built-in default rules per org
the first time the recommendation engine runs (FR-BRE-02).

Revision ID: 0013
Revises: 0012
"""

from __future__ import annotations

from datetime import datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0013"
down_revision = "0012"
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
        "business_rules",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("conditions", _JSON, nullable=False),
        sa.Column(
            "effect",
            sa.Enum(
                "block",
                "cap_discount",
                "require_approval",
                "force_escalate",
                name="rule_effect",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=False,
        ),
        sa.Column("effect_params", _JSON, nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name="fk_business_rules_org_id_organizations"
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name="fk_business_rules_created_by_users"
        ),
    )
    op.create_index("ix_business_rules_org_id", "business_rules", ["org_id"])
    op.create_index("ix_business_rules_org_active", "business_rules", ["org_id", "is_active"])

    op.execute("ALTER TABLE business_rules ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE business_rules FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY org_isolation ON business_rules "
        f"USING ({_ORG_PREDICATE}) WITH CHECK ({_ORG_PREDICATE})"
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS org_isolation ON business_rules")
    op.drop_table("business_rules")
