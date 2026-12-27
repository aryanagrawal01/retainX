"""Recommendations (M10, ADR-0011).

Adds ``recommendations`` with the standard ENABLE + FORCE RLS org-isolation
policy (ADR-0003/0004). References ``churn_predictions`` and
``action_catalog``, both already present (migrations 0008, 0012).

Revision ID: 0014
Revises: 0013
"""

from __future__ import annotations

from datetime import datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0014"
down_revision = "0013"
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
        "recommendations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("churn_prediction_id", sa.Uuid(), nullable=False),
        sa.Column("action_id", sa.Uuid(), nullable=False),
        sa.Column("rank", sa.SmallInteger(), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("reason_codes", _JSON, nullable=False),
        sa.Column("success_probability", sa.Numeric(6, 5), nullable=False),
        sa.Column("estimated_cost", sa.Numeric(12, 2), nullable=False),
        sa.Column("expected_value_saved", sa.Numeric(14, 2), nullable=False),
        sa.Column("applied_rules", _JSON, nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "proposed",
                "accepted",
                "dismissed",
                "superseded",
                name="recommendation_status",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=False,
        ),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name="fk_recommendations_org_id_organizations"
        ),
        sa.ForeignKeyConstraint(
            ["churn_prediction_id"],
            ["churn_predictions.id"],
            name="fk_recommendations_churn_prediction_id_churn_predictions",
        ),
        sa.ForeignKeyConstraint(
            ["action_id"], ["action_catalog.id"], name="fk_recommendations_action_id_action_catalog"
        ),
    )
    op.create_index("ix_recommendations_org_id", "recommendations", ["org_id"])
    op.create_index(
        "ix_recommendations_org_cust_time",
        "recommendations",
        ["org_id", "customer_id", "generated_at"],
    )

    op.execute("ALTER TABLE recommendations ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE recommendations FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY org_isolation ON recommendations "
        f"USING ({_ORG_PREDICATE}) WITH CHECK ({_ORG_PREDICATE})"
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS org_isolation ON recommendations")
    op.drop_table("recommendations")
