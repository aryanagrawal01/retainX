"""Customer health scores and org settings.

Adds ``health_scores`` (versioned composite scores + pillar breakdown) and
``org_settings`` (tunable health weights/thresholds). Both get the standard
ENABLE + FORCE RLS org-isolation policy (ADR-0003/0004).

Revision ID: 0005
Revises: 0004
"""

from __future__ import annotations

from datetime import datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

_JSON = sa.JSON().with_variant(postgresql.JSONB, "postgresql")
_ORG_PREDICATE = "org_id = nullif(current_setting('app.current_org', true), '')::uuid"
_RLS_TABLES = ("health_scores", "org_settings")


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
        "health_scores",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("score", sa.Numeric(5, 2), nullable=False),
        sa.Column(
            "band",
            sa.Enum(
                "healthy",
                "warning",
                "high_risk",
                "critical",
                name="health_band",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=False,
        ),
        sa.Column("pillar_breakdown", _JSON, nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name="fk_health_scores_org_id_organizations"
        ),
    )
    op.create_index("ix_health_scores_org_id", "health_scores", ["org_id"])
    op.create_index(
        "ix_health_scores_org_cust_time",
        "health_scores",
        ["org_id", "customer_id", "computed_at"],
    )

    op.create_table(
        "org_settings",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("health_weights", _JSON, nullable=False),
        sa.Column("health_thresholds", _JSON, nullable=False),
        sa.Column("observation_window_days", sa.Integer(), nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name="fk_org_settings_org_id_organizations"
        ),
        sa.UniqueConstraint("org_id", name="uq_org_settings_org"),
    )
    op.create_index("ix_org_settings_org_id", "org_settings", ["org_id"])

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
    op.drop_table("org_settings")
    op.drop_table("health_scores")
