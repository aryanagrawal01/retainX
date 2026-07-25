"""Metric events (M15, ADR-0016): the lightweight in-app metrics module
(ARCHITECTURE.md section 24) — an append-only event log the admin System
Health panel aggregates over at query time. Adds ``metric_events`` with the
standard ENABLE + FORCE RLS org-isolation policy (ADR-0003/0004).

Revision ID: 0022
Revises: 0021
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None

_ORG_PREDICATE = "org_id = nullif(current_setting('app.current_org', true), '')::uuid"


def upgrade() -> None:
    op.create_table(
        "metric_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("metric_name", sa.String(50), nullable=False),
        sa.Column("value", sa.Numeric(14, 4), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name="fk_metric_events_org_id_organizations"
        ),
    )
    op.create_index("ix_metric_events_org_id", "metric_events", ["org_id"])
    op.create_index(
        "ix_metric_events_org_name_time", "metric_events", ["org_id", "metric_name", "recorded_at"]
    )

    op.execute("ALTER TABLE metric_events ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE metric_events FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY org_isolation ON metric_events "
        f"USING ({_ORG_PREDICATE}) WITH CHECK ({_ORG_PREDICATE})"
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS org_isolation ON metric_events")
    op.drop_table("metric_events")
