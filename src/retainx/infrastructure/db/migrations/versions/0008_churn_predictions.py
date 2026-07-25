"""Churn predictions (inference results).

Adds ``churn_predictions`` with the standard ENABLE + FORCE RLS org-isolation
policy (ADR-0003/0004). Append-only prediction history; model/feature-set
versions are denormalized for self-describing, reproducible records. SHAP
drivers, reason codes, and confidence are added by the root-cause milestone
(incremental-column pattern, ADR-0006).

Revision ID: 0008
Revises: 0007
"""

from __future__ import annotations

from datetime import datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0008"
down_revision = "0007"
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
        "churn_predictions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("model_id", sa.Uuid(), nullable=False),
        sa.Column("model_version", sa.Integer(), nullable=False),
        sa.Column("feature_set_version", sa.String(20), nullable=False),
        sa.Column("feature_snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("scoring_run_id", sa.Uuid(), nullable=False),
        sa.Column("predicted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("probability", sa.Numeric(6, 5), nullable=False),
        sa.Column("predicted_churn", sa.Boolean(), nullable=False),
        sa.Column(
            "risk_band",
            sa.Enum(
                "low",
                "medium",
                "high",
                "critical",
                name="risk_band",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=False,
        ),
        sa.Column("prediction_metadata", _JSON, nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name="fk_churn_predictions_org_id_organizations"
        ),
        sa.ForeignKeyConstraint(
            ["model_id"], ["ml_models.id"], name="fk_churn_predictions_model_id_ml_models"
        ),
    )
    op.create_index("ix_churn_predictions_org_id", "churn_predictions", ["org_id"])
    op.create_index(
        "ix_churn_predictions_org_cust_time",
        "churn_predictions",
        ["org_id", "customer_id", "predicted_at"],
    )
    op.create_index(
        "ix_churn_predictions_org_band_time",
        "churn_predictions",
        ["org_id", "risk_band", "predicted_at"],
    )

    op.execute("ALTER TABLE churn_predictions ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE churn_predictions FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY org_isolation ON churn_predictions "
        f"USING ({_ORG_PREDICATE}) WITH CHECK ({_ORG_PREDICATE})"
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS org_isolation ON churn_predictions")
    op.drop_table("churn_predictions")
