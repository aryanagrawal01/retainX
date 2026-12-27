"""Notifications (M15, ADR-0016).

Adds ``notifications`` with the standard ENABLE + FORCE RLS org-isolation
policy (ADR-0003/0004). ``created_at``/``updated_at`` (``TimestampMixin``)
are an addition beyond the architecture's §9.6 schema sketch, which omitted
a timestamp column entirely — every other entity in this codebase carries
one, and the notification center cannot sort "most recent first" without it.

Revision ID: 0020
Revises: 0019
"""

from __future__ import annotations

from datetime import datetime

import sqlalchemy as sa
from alembic import op

revision = "0020"
down_revision = "0019"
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
        "notifications",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("type", sa.String(50), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column("link_entity_type", sa.String(50), nullable=True),
        sa.Column("link_entity_id", sa.Uuid(), nullable=True),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name="fk_notifications_org_id_organizations"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_notifications_user_id_users"),
    )
    op.create_index("ix_notifications_org_id", "notifications", ["org_id"])
    op.create_index(
        "ix_notifications_org_user_created", "notifications", ["org_id", "user_id", "created_at"]
    )

    op.execute("ALTER TABLE notifications ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE notifications FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY org_isolation ON notifications "
        f"USING ({_ORG_PREDICATE}) WITH CHECK ({_ORG_PREDICATE})"
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS org_isolation ON notifications")
    op.drop_table("notifications")
