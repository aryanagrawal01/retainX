"""Notification DTOs (FR-NOT-01)."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from retainx.domain.entities import Notification


class NotificationDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    type: str
    title: str
    body: str | None
    link_entity_type: str | None
    link_entity_id: UUID | None
    read_at: datetime | None
    created_at: datetime

    @classmethod
    def from_entity(cls, notification: Notification) -> NotificationDTO:
        return cls(
            id=notification.id,
            type=notification.type,
            title=notification.title,
            body=notification.body,
            link_entity_type=notification.link_entity_type,
            link_entity_id=notification.link_entity_id,
            read_at=notification.read_at,
            created_at=notification.created_at,
        )
