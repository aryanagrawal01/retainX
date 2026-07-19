"""Baseline revision.

Establishes the Alembic version table so readiness checks can compare the
database revision against the head from M1 onward. Schema objects begin in
M2 (identity & tenancy).

Revision ID: 0001
Revises: None
"""

from __future__ import annotations

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Baseline: no schema objects yet; stamps the version table."""


def downgrade() -> None:
    """Nothing to remove."""
