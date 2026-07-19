"""Authentication DTOs and requests."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from retainx.domain.entities import User
from retainx.domain.enums import Role
from retainx.features.organization.schemas import OrganizationDTO


class RegisterOrgRequest(BaseModel):
    organization_name: str = Field(min_length=2, max_length=200)
    email: EmailStr
    password: str = Field(min_length=1)  # policy enforced by the service
    full_name: str = Field(min_length=1, max_length=200)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1)
    new_password: str = Field(min_length=1)


class AcceptInviteRequest(BaseModel):
    token: str = Field(min_length=1)
    full_name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=1)


class UserDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    email: str
    full_name: str
    role: Role
    is_active: bool
    last_login_at: datetime | None

    @classmethod
    def from_entity(cls, user: User) -> UserDTO:
        return cls(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            role=user.role,
            is_active=user.is_active,
            last_login_at=user.last_login_at,
        )


class AuthResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    token: str
    user: UserDTO
    organization: OrganizationDTO
