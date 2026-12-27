"""Organization DTOs and requests."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from retainx.domain.entities import Invitation, Organization
from retainx.domain.enums import Role


class OrganizationDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    name: str
    slug: str
    industry: str | None
    currency: str
    timezone: str
    fiscal_year_start: int
    is_active: bool

    @classmethod
    def from_entity(cls, org: Organization) -> OrganizationDTO:
        return cls(
            id=org.id,
            name=org.name,
            slug=org.slug,
            industry=org.industry,
            currency=org.currency,
            timezone=org.timezone,
            fiscal_year_start=org.fiscal_year_start,
            is_active=org.is_active,
        )


class UpdateOrgRequest(BaseModel):
    """Partial update; ``None`` means "leave unchanged"."""

    name: str | None = Field(default=None, min_length=2, max_length=200)
    industry: str | None = Field(default=None, max_length=100)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    timezone: str | None = Field(default=None, max_length=64)
    fiscal_year_start: int | None = Field(default=None, ge=1, le=12)


class InviteUserRequest(BaseModel):
    email: EmailStr
    role: Role


class InvitationDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    email: str
    role: Role
    expires_at: datetime
    # The raw token is present only in the response that created the
    # invitation; it is never retrievable again (only its hash is stored).
    token: str | None = None

    @classmethod
    def from_entity(cls, invitation: Invitation, token: str | None = None) -> InvitationDTO:
        return cls(
            id=invitation.id,
            email=invitation.email,
            role=invitation.role,
            expires_at=invitation.expires_at,
            token=token,
        )
