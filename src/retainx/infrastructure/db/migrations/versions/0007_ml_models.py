"""ML model registry: ml_models.

Adds ``ml_models`` with the standard ENABLE + FORCE RLS org-isolation policy
(ADR-0003/0004) and a partial unique index guaranteeing at most one
``production`` model per (org, model_type) — the exactly-one-production
constraint (ARCHITECTURE.md section 15.4).

Revision ID: 0007
Revises: 0006
"""

from __future__ import annotations

from datetime import datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0007"
down_revision = "0006"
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
        "ml_models",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column(
            "model_type",
            sa.Enum(
                "churn",
                "clv",
                "clustering",
                name="ml_model_type",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("algorithm", sa.String(50), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "staging",
                "production",
                "archived",
                name="ml_model_status",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=False,
        ),
        sa.Column("feature_set_version", sa.String(20), nullable=False),
        sa.Column("hyperparameters", _JSON, nullable=False),
        sa.Column("metrics", _JSON, nullable=False),
        sa.Column("training_rows", sa.Integer(), nullable=False),
        sa.Column("training_data_hash", sa.String(64), nullable=False),
        sa.Column("artifact_path", sa.String(500), nullable=False),
        sa.Column("trained_by", sa.Uuid(), nullable=True),
        sa.Column("trained_at", sa.DateTime(timezone=True), nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name="fk_ml_models_org_id_organizations"
        ),
        sa.ForeignKeyConstraint(["trained_by"], ["users.id"], name="fk_ml_models_trained_by_users"),
        sa.UniqueConstraint(
            "org_id", "model_type", "version", name="uq_ml_models_org_type_version"
        ),
    )
    op.create_index("ix_ml_models_org_id", "ml_models", ["org_id"])
    op.create_index("ix_ml_models_org_type_status", "ml_models", ["org_id", "model_type", "status"])
    # Exactly one production model per (org, model_type).
    op.create_index(
        "uq_ml_models_one_production",
        "ml_models",
        ["org_id", "model_type"],
        unique=True,
        postgresql_where=sa.text("status = 'production'"),
    )

    op.execute("ALTER TABLE ml_models ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE ml_models FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY org_isolation ON ml_models "
        f"USING ({_ORG_PREDICATE}) WITH CHECK ({_ORG_PREDICATE})"
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS org_isolation ON ml_models")
    op.drop_table("ml_models")
