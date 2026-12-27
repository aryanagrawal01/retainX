"""In-memory fakes implementing the domain protocols for service unit tests.

They mirror the real repositories' org-scoping semantics exactly: scoped
methods filter by org_id; ``_global`` methods do not (pre-auth flows).
"""

from __future__ import annotations

from datetime import datetime
from types import TracebackType
from typing import Self, cast
from uuid import UUID

from sqlalchemy.orm import Session

from retainx.core.pagination import Page, PageRequest
from retainx.domain.entities import AuditLog, Invitation, Organization, User, UserSession
from retainx.domain.enums import Role


class _FakeSession:
    """Stands in for a real ``Session``: fake repo factories ignore it
    entirely, but service code may still call ``session.flush()`` between a
    same-transaction write and read (real sessions are not autoflushed —
    infrastructure/db/session.py), so that one method must be a safe no-op
    rather than raising on a bare ``None``."""

    def flush(self) -> None:
        return None


class FakeUnitOfWork:
    def __init__(self) -> None:
        self.committed = False
        self.rolled_back = False
        self.bound_orgs: list[UUID] = []
        self.entered = False

    @property
    def session(self) -> Session:
        return cast(Session, _FakeSession())

    def __enter__(self) -> Self:
        self.entered = True
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.entered = False

    def commit(self) -> None:
        self.committed = True

    def rollback(self) -> None:
        self.rolled_back = True

    def bind_org(self, org_id: UUID) -> None:
        self.bound_orgs.append(org_id)


class FakeUowFactory:
    """Creates a fresh UoW per use case (detached audit opens its own)."""

    def __init__(self) -> None:
        self.created: list[FakeUnitOfWork] = []

    def __call__(self) -> FakeUnitOfWork:
        uow = FakeUnitOfWork()
        self.created.append(uow)
        return uow


class InMemoryOrganizationRepository:
    def __init__(self) -> None:
        self.rows: dict[UUID, Organization] = {}

    def add(self, org: Organization) -> None:
        self.rows[org.id] = org

    def get(self, org_id: UUID) -> Organization | None:
        return self.rows.get(org_id)

    def get_by_slug(self, slug: str) -> Organization | None:
        return next((o for o in self.rows.values() if o.slug == slug), None)


class InMemoryUserRepository:
    def __init__(self) -> None:
        self.rows: dict[UUID, User] = {}

    def add(self, user: User) -> None:
        self.rows[user.id] = user

    def get(self, org_id: UUID, user_id: UUID) -> User | None:
        user = self.rows.get(user_id)
        return user if user is not None and user.org_id == org_id else None

    def get_by_email_global(self, email: str) -> User | None:
        return next((u for u in self.rows.values() if u.email == email), None)

    def list_page(self, org_id: UUID, page: PageRequest) -> Page[User]:
        members = [u for u in self.rows.values() if u.org_id == org_id]
        window = members[page.offset : page.offset + page.page_size]
        return Page.build(items=window, total=len(members), request=page)

    def count_active_admins(self, org_id: UUID) -> int:
        return sum(
            1
            for u in self.rows.values()
            if u.org_id == org_id and u.role is Role.ADMIN and u.is_active
        )


class InMemorySessionRepository:
    def __init__(self) -> None:
        self.rows: dict[UUID, UserSession] = {}

    def add(self, session_row: UserSession) -> None:
        self.rows[session_row.id] = session_row

    def get_global(self, session_id: UUID) -> UserSession | None:
        return self.rows.get(session_id)

    def revoke_all_for_user(self, org_id: UUID, user_id: UUID, revoked_at: datetime) -> int:
        revoked = 0
        for row in self.rows.values():
            if row.org_id == org_id and row.user_id == user_id and row.revoked_at is None:
                row.revoked_at = revoked_at
                revoked += 1
        return revoked


class InMemoryInvitationRepository:
    def __init__(self) -> None:
        self.rows: dict[UUID, Invitation] = {}

    def add(self, invitation: Invitation) -> None:
        self.rows[invitation.id] = invitation

    def get(self, org_id: UUID, invitation_id: UUID) -> Invitation | None:
        invitation = self.rows.get(invitation_id)
        return invitation if invitation is not None and invitation.org_id == org_id else None

    def get_by_token_hash_global(self, token_hash: str) -> Invitation | None:
        return next((i for i in self.rows.values() if i.token_hash == token_hash), None)


class InMemoryAuditLogRepository:
    def __init__(self) -> None:
        self.rows: list[AuditLog] = []

    def add(self, entry: AuditLog) -> None:
        entry.id = len(self.rows) + 1  # stands in for the DB identity column
        self.rows.append(entry)

    def list_page(
        self, org_id: UUID, page: PageRequest, action: str | None = None
    ) -> Page[AuditLog]:
        matches = [
            e for e in self.rows if e.org_id == org_id and (action is None or e.action == action)
        ]
        matches.sort(key=lambda e: (e.occurred_at, e.id), reverse=True)
        window = matches[page.offset : page.offset + page.page_size]
        return Page.build(items=window, total=len(matches), request=page)

    # Test conveniences -------------------------------------------------------

    def actions_for(self, org_id: UUID) -> list[str]:
        return [e.action for e in self.rows if e.org_id == org_id]

    def has_action(self, org_id: UUID, action: str) -> bool:
        return action in self.actions_for(org_id)
