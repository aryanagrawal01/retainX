"""Notification writer (same-transaction, mirrors ``AuditWriter``) and the
user-facing read/mark-read service (FR-NOT-01).

``NotificationWriter.emit_in`` is called by other services inside their own
existing transaction — the same pattern ``AuditWriter.record_in`` already
established — so a critical-risk snapshot, a campaign submitted for
approval, an import finishing, or a model being promoted all write their
notification atomically with the mutation that triggered it.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from retainx.core.auth_context import AuthContext
from retainx.core.authz import AccessGuard, Permission
from retainx.core.pagination import MAX_PAGE_SIZE, Page, PageRequest
from retainx.core.time import Clock
from retainx.domain.entities import Notification
from retainx.domain.enums import NotificationType, Role
from retainx.domain.interfaces.repositories import NotificationRepository, UserRepository
from retainx.domain.interfaces.uow import UnitOfWorkFactory
from retainx.features.notifications.schemas import NotificationDTO

NotificationRepoFactory = Callable[[Session], NotificationRepository]


def recipients_with_roles(
    users_repo: UserRepository, org_id: UUID, roles: Sequence[Role]
) -> list[UUID]:
    """Every active user in the org holding one of ``roles`` — the fan-out
    target for a notification aimed at a persona rather than one specific
    user (e.g. "an approver," "an analyst"). Orgs are small enough that a
    single ``MAX_PAGE_SIZE`` page covers the realistic case."""
    page = users_repo.list_page(org_id, PageRequest(page=1, page_size=MAX_PAGE_SIZE))
    return [u.id for u in page.items if u.role in roles and u.is_active]


class NotificationWriter:
    def emit_in(
        self,
        session: Session,
        repo_factory: NotificationRepoFactory,
        *,
        org_id: UUID,
        user_id: UUID,
        notif_type: NotificationType,
        title: str,
        body: str | None = None,
        link_entity_type: str | None = None,
        link_entity_id: UUID | None = None,
    ) -> None:
        repo_factory(session).add(
            Notification(
                id=uuid4(),
                org_id=org_id,
                user_id=user_id,
                type=notif_type.value,
                title=title,
                body=body,
                link_entity_type=link_entity_type,
                link_entity_id=link_entity_id,
                read_at=None,
            )
        )


class NotificationService:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        notifications: NotificationRepoFactory,
        guard: AccessGuard,
        clock: Clock,
    ) -> None:
        self._uow_factory = uow_factory
        self._notifications = notifications
        self._guard = guard
        self._clock = clock

    def list_notifications(
        self, ctx: AuthContext, page: PageRequest, *, unread_only: bool = False
    ) -> Page[NotificationDTO]:
        self._guard.require(ctx, Permission.NOTIFICATION_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            result = self._notifications(uow.session).list_for_user(
                ctx.org_id, ctx.user_id, page, unread_only=unread_only
            )
            return Page(
                items=tuple(NotificationDTO.from_entity(n) for n in result.items),
                total=result.total,
                page=result.page,
                page_size=result.page_size,
            )

    def unread_count(self, ctx: AuthContext) -> int:
        self._guard.require(ctx, Permission.NOTIFICATION_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            return self._notifications(uow.session).unread_count(ctx.org_id, ctx.user_id)

    def mark_read(self, ctx: AuthContext, notification_ids: Sequence[UUID]) -> int:
        self._guard.require(ctx, Permission.NOTIFICATION_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            count = self._notifications(uow.session).mark_read(
                ctx.org_id, ctx.user_id, notification_ids, self._clock.now()
            )
            uow.commit()
            return count
