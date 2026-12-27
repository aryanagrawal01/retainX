"""ROI scenario entity (ARCHITECTURE.md section 9.5, FR-ROI).

``inputs``/``results`` are stored as opaque JSONB snapshots of the request
and the computed three-band result at save time — a scenario is a point-in-
time record, not a live query, so it stays comparable even if the action
catalog or effectiveness data it was based on later changes.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import JSON, ForeignKey, String, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from retainx.domain.entities.base import Base, OrgScopedMixin, TimestampMixin

JSON_VARIANT = JSON().with_variant(JSONB, "postgresql")


class RoiScenario(OrgScopedMixin, TimestampMixin, Base):
    __tablename__ = "roi_scenarios"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False)
    inputs: Mapped[dict[str, Any]] = mapped_column(JSON_VARIANT, nullable=False)
    results: Mapped[dict[str, Any]] = mapped_column(JSON_VARIANT, nullable=False)
