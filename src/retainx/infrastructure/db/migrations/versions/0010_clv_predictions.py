"""CLV predictions (M9, ADR-0010).

Adds ``clv_predictions`` with the standard ENABLE + FORCE RLS org-isolation
policy (ADR-0003/0004). Append-only, like ``churn_predictions``; ``model_id``
is nullable because a heuristic-fallback prediction has no backing model.

Revision ID: 0010
Revises: 0009
"""

from __future__ import annotations

from datetime import datetime

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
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
        "clv_predictions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("model_id", sa.Uuid(), nullable=True),
        sa.Column("predicted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expected_revenue_12m", sa.Numeric(14, 2), nullable=False),
        sa.Column("expected_revenue_24m", sa.Numeric(14, 2), nullable=False),
        sa.Column("expected_profit_12m", sa.Numeric(14, 2), nullable=False),
        sa.Column("expected_lifespan_months", sa.Numeric(6, 1), nullable=False),
        sa.Column("retention_value", sa.Numeric(14, 2), nullable=False),
        sa.Column(
            "method",
            sa.Enum(
                "model",
                "heuristic",
                name="clv_method",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=False,
        ),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name="fk_clv_predictions_org_id_organizations"
        ),
        sa.ForeignKeyConstraint(
            ["model_id"], ["ml_models.id"], name="fk_clv_predictions_model_id_ml_models"
        ),
    )
    op.create_index("ix_clv_predictions_org_id", "clv_predictions", ["org_id"])
    op.create_index(
        "ix_clv_predictions_org_cust_time",
        "clv_predictions",
        ["org_id", "customer_id", "predicted_at"],
    )
    op.create_index(
        "ix_clv_predictions_org_retention_value",
        "clv_predictions",
        ["org_id", "retention_value"],
    )

    op.execute("ALTER TABLE clv_predictions ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE clv_predictions FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY org_isolation ON clv_predictions "
        f"USING ({_ORG_PREDICATE}) WITH CHECK ({_ORG_PREDICATE})"
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS org_isolation ON clv_predictions")
    op.drop_table("clv_predictions")
