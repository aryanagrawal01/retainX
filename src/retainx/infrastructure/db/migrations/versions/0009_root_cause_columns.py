"""Root-cause columns on churn_predictions (M9, ADR-0010).

Incremental-column pattern (ADR-0006): ``churn_predictions`` was created in
migration 0008 with only the M8-relevant columns; this adds ``confidence``,
``shap_values``, and ``reason_codes`` without a backfill — all three are
nullable-safe (server-defaulted), so the M8 rows already in the table stay
valid as-is.

Revision ID: 0009
Revises: 0008
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

_JSON = sa.JSON().with_variant(postgresql.JSONB, "postgresql")


def upgrade() -> None:
    op.add_column(
        "churn_predictions",
        sa.Column("confidence", sa.Numeric(6, 5), nullable=False, server_default=sa.text("0")),
    )
    op.add_column(
        "churn_predictions",
        sa.Column("shap_values", _JSON, nullable=False, server_default=sa.text("'[]'")),
    )
    op.add_column(
        "churn_predictions",
        sa.Column("reason_codes", _JSON, nullable=False, server_default=sa.text("'[]'")),
    )


def downgrade() -> None:
    op.drop_column("churn_predictions", "reason_codes")
    op.drop_column("churn_predictions", "shap_values")
    op.drop_column("churn_predictions", "confidence")
