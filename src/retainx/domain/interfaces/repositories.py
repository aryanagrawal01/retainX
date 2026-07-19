"""Repository protocols (ARCHITECTURE.md section 14).

Every method on a tenant-owned aggregate takes ``org_id`` first — there is no
way to query without it. Methods suffixed ``_global`` are the deliberate,
documented exceptions used by pre-authentication flows (login, session
verification, invitation acceptance), where the caller's organization is by
definition not yet known; each returns a single row located by an
unguessable credential (unique email or a 256-bit token hash).
"""

from __future__ import annotations

from datetime import datetime
from typing import Protocol
from uuid import UUID

from retainx.core.pagination import Page, PageRequest
from retainx.domain.entities import AuditLog, Invitation, Organization, User, UserSession


class OrganizationRepository(Protocol):
    """The tenant root; keyed by its own id, not org-scoped."""

    def add(self, org: Organization) -> None: ...
    def get(self, org_id: UUID) -> Organization | None: ...
    def get_by_slug(self, slug: str) -> Organization | None: ...


class UserRepository(Protocol):
    def add(self, user: User) -> None: ...
    def get(self, org_id: UUID, user_id: UUID) -> User | None: ...
    def get_by_email_global(self, email: str) -> User | None:
        """Pre-auth lookup for login/registration uniqueness. Never expose to UI."""
        ...

    def list_page(self, org_id: UUID, page: PageRequest) -> Page[User]: ...
    def count_active_admins(self, org_id: UUID) -> int: ...


class SessionRepository(Protocol):
    def add(self, session: UserSession) -> None: ...
    def get_global(self, session_id: UUID) -> UserSession | None:
        """Pre-auth lookup during session verification (org comes from the row)."""
        ...

    def revoke_all_for_user(self, org_id: UUID, user_id: UUID, revoked_at: datetime) -> int:
        """Revoke every live session for a user; returns the number revoked."""
        ...


class InvitationRepository(Protocol):
    def add(self, invitation: Invitation) -> None: ...
    def get(self, org_id: UUID, invitation_id: UUID) -> Invitation | None: ...
    def get_by_token_hash_global(self, token_hash: str) -> Invitation | None:
        """Pre-auth lookup during invitation acceptance."""
        ...


class AuditLogRepository(Protocol):
    def add(self, entry: AuditLog) -> None: ...
    def list_page(
        self, org_id: UUID, page: PageRequest, action: str | None = None
    ) -> Page[AuditLog]: ...
