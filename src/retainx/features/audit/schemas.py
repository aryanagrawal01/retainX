"""Audit DTOs."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from retainx.domain.entities import AuditLog


class AuditLogDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: int
    actor_id: UUID | None
    action: str
    entity_type: str | None
    entity_id: UUID | None
    detail: dict[str, Any]
    occurred_at: datetime

    @classmethod
    def from_entity(cls, entry: AuditLog) -> AuditLogDTO:
        return cls(
            id=entry.id,
            actor_id=entry.actor_id,
            action=entry.action,
            entity_type=entry.entity_type,
            entity_id=entry.entity_id,
            detail=entry.detail,
            occurred_at=entry.occurred_at,
        )
