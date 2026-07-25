"""Action catalog (M10, ADR-0011).

Adds ``action_catalog`` with the standard ENABLE + FORCE RLS org-isolation
policy (ADR-0003/0004). Seeded with built-in defaults per org the first time
the recommendation engine runs for that org (``recommendations/defaults.py``).

Revision ID: 0012
Revises: 0011
"""

from __future__ import annotations

from datetime import datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0012"
down_revision = "0011"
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
        "action_catalog",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(50), nullable=False),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column(
            "category",
            sa.Enum(
                "offer",
                "touch",
                "service",
                "program",
                name="action_category",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=False,
        ),
        sa.Column("default_cost", sa.Numeric(12, 2), nullable=False),
        sa.Column("default_success_prob", sa.Numeric(6, 5), nullable=False),
        sa.Column("parameters_schema", _JSON, nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name="fk_action_catalog_org_id_organizations"
        ),
        sa.UniqueConstraint("org_id", "code", name="uq_action_catalog_org_code"),
    )
    op.create_index("ix_action_catalog_org_id", "action_catalog", ["org_id"])

    op.execute("ALTER TABLE action_catalog ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE action_catalog FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY org_isolation ON action_catalog "
        f"USING ({_ORG_PREDICATE}) WITH CHECK ({_ORG_PREDICATE})"
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS org_isolation ON action_catalog")
    op.drop_table("action_catalog")
