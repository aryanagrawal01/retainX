"""``campaigns.simulation_id`` (M12, ADR-0013).

Incremental-column pattern (ADR-0006): ``campaigns`` was created in
migration 0016 without this column because ``roi_scenarios`` did not exist
yet. Nullable — most campaigns are not built from a saved scenario.

Revision ID: 0019
Revises: 0018
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("campaigns", sa.Column("simulation_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_campaigns_simulation_id_roi_scenarios",
        "campaigns",
        "roi_scenarios",
        ["simulation_id"],
        ["id"],
    )


def downgrade() -> None:
    op.drop_constraint("fk_campaigns_simulation_id_roi_scenarios", "campaigns", type_="foreignkey")
    op.drop_column("campaigns", "simulation_id")
