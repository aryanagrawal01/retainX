"""Identity & audit repositories (M2 aggregates)."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from retainx.core.pagination import Page, PageRequest
from retainx.domain.entities import AuditLog, Invitation, Organization, User, UserSession
from retainx.domain.enums import Role
from retainx.infrastructure.repositories.base import OrgScopedRepository


class SqlOrganizationRepository:
    """Tenant root — keyed by its own id (not org-scoped by definition)."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, org: Organization) -> None:
        self._session.add(org)

    def get(self, org_id: UUID) -> Organization | None:
        return self._session.get(Organization, org_id)

    def get_by_slug(self, slug: str) -> Organization | None:
        return self._session.execute(
            select(Organization).where(Organization.slug == slug)
        ).scalar_one_or_none()


class SqlUserRepository(OrgScopedRepository[User]):
    def __init__(self, session: Session) -> None:
        super().__init__(session, User)

    def add(self, user: User) -> None:
        self._session.add(user)

    def get(self, org_id: UUID, user_id: UUID) -> User | None:
        return self._session.execute(
            self._scoped(org_id).where(User.id == user_id)
        ).scalar_one_or_none()

    def get_by_email_global(self, email: str) -> User | None:
        # Pre-auth exception (see domain.interfaces.repositories): login and
        # registration-uniqueness must search across organizations.
        return self._session.execute(select(User).where(User.email == email)).scalar_one_or_none()

    def list_page(self, org_id: UUID, page: PageRequest) -> Page[User]:
        stmt = self._scoped(org_id).order_by(User.created_at.asc(), User.id.asc())
        return self._paginate(stmt, page)

    def count_active_admins(self, org_id: UUID) -> int:
        return self._session.execute(
            select(func.count())
            .select_from(User)
            .where(User.org_id == org_id, User.role == Role.ADMIN, User.is_active.is_(True))
        ).scalar_one()


class SqlSessionRepository(OrgScopedRepository[UserSession]):
    def __init__(self, session: Session) -> None:
        super().__init__(session, UserSession)

    def add(self, session_row: UserSession) -> None:
        self._session.add(session_row)

    def get_global(self, session_id: UUID) -> UserSession | None:
        # Pre-auth exception: verification locates the row by the JWT's sid
        # before the caller's org is established.
        return self._session.get(UserSession, session_id)

    def revoke_all_for_user(self, org_id: UUID, user_id: UUID, revoked_at: datetime) -> int:
        result = self._session.execute(
            update(UserSession)
            .where(
                UserSession.org_id == org_id,
                UserSession.user_id == user_id,
                UserSession.revoked_at.is_(None),
            )
            .values(revoked_at=revoked_at)
        )
        return result.rowcount


class SqlInvitationRepository(OrgScopedRepository[Invitation]):
    def __init__(self, session: Session) -> None:
        super().__init__(session, Invitation)

    def add(self, invitation: Invitation) -> None:
        self._session.add(invitation)

    def get(self, org_id: UUID, invitation_id: UUID) -> Invitation | None:
        return self._session.execute(
            self._scoped(org_id).where(Invitation.id == invitation_id)
        ).scalar_one_or_none()

    def get_by_token_hash_global(self, token_hash: str) -> Invitation | None:
        # Pre-auth exception: acceptance locates the row by 256-bit token hash.
        return self._session.execute(
            select(Invitation).where(Invitation.token_hash == token_hash)
        ).scalar_one_or_none()


class SqlAuditLogRepository(OrgScopedRepository[AuditLog]):
    """Append + read only; no update/delete methods exist by design."""

    def __init__(self, session: Session) -> None:
        super().__init__(session, AuditLog)

    def add(self, entry: AuditLog) -> None:
        self._session.add(entry)

    def list_page(
        self, org_id: UUID, page: PageRequest, action: str | None = None
    ) -> Page[AuditLog]:
        stmt = self._scoped(org_id)
        if action is not None:
            stmt = stmt.where(AuditLog.action == action)
        stmt = stmt.order_by(AuditLog.occurred_at.desc(), AuditLog.id.desc())
        return self._paginate(stmt, page)
