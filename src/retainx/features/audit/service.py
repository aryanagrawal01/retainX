"""Audit writer (same-transaction + detached) and admin query service.

Successful mutations audit inside the use case's transaction (section 17.5).
Denials and failed logins audit in a *detached* transaction, because the
failing use case's transaction rolls back.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from retainx.core.auth_context import AuthContext
from retainx.core.authz import AccessGuard, Permission
from retainx.core.pagination import Page, PageRequest
from retainx.core.time import Clock
from retainx.domain.entities import AuditLog
from retainx.domain.interfaces.repositories import AuditLogRepository
from retainx.domain.interfaces.uow import UnitOfWorkFactory
from retainx.features.audit.actions import AuditAction
from retainx.features.audit.schemas import AuditLogDTO

AuditRepoFactory = Callable[[Session], AuditLogRepository]


class AuditWriter:
    """Write-only; deliberately has no dependency on the access guard so it
    can serve as the guard's denial recorder without a cycle."""

    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        repo_factory: AuditRepoFactory,
        clock: Clock,
    ) -> None:
        self._uow_factory = uow_factory
        self._repo_factory = repo_factory
        self._clock = clock

    def record_in(
        self,
        session: Session,
        *,
        org_id: UUID,
        actor_id: UUID | None,
        action: AuditAction,
        entity_type: str | None = None,
        entity_id: UUID | None = None,
        detail: dict[str, Any] | None = None,
        ip_address: str | None = None,
    ) -> None:
        """Append an entry inside the caller's transaction."""
        self._repo_factory(session).add(
            AuditLog(
                org_id=org_id,
                actor_id=actor_id,
                action=action.value,
                entity_type=entity_type,
                entity_id=entity_id,
                detail=detail or {},
                ip_address=ip_address,
                occurred_at=self._clock.now(),
            )
        )

    def record_detached(
        self,
        *,
        org_id: UUID,
        actor_id: UUID | None,
        action: AuditAction,
        entity_type: str | None = None,
        entity_id: UUID | None = None,
        detail: dict[str, Any] | None = None,
    ) -> None:
        """Append an entry in its own transaction (survives caller rollback)."""
        with self._uow_factory() as uow:
            self.record_in(
                uow.session,
                org_id=org_id,
                actor_id=actor_id,
                action=action,
                entity_type=entity_type,
                entity_id=entity_id,
                detail=detail,
            )
            uow.commit()

    def denial_recorder(self) -> Callable[[AuthContext, str], None]:
        """Adapter wired into ``AccessGuard`` by the container."""

        def record(ctx: AuthContext, attempted: str) -> None:
            self.record_detached(
                org_id=ctx.org_id,
                actor_id=ctx.user_id,
                action=AuditAction.PERMISSION_DENIED,
                detail={"attempted": attempted, "role": ctx.role.value},
            )

        return record


class AuditService:
    """Admin-facing reads over the audit trail."""

    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        repo_factory: AuditRepoFactory,
        guard: AccessGuard,
    ) -> None:
        self._uow_factory = uow_factory
        self._repo_factory = repo_factory
        self._guard = guard

    def list_page(
        self, ctx: AuthContext, page: PageRequest, action: str | None = None
    ) -> Page[AuditLogDTO]:
        self._guard.require(ctx, Permission.AUDIT_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            result = self._repo_factory(uow.session).list_page(ctx.org_id, page, action)
            return Page(
                items=tuple(AuditLogDTO.from_entity(entry) for entry in result.items),
                total=result.total,
                page=result.page,
                page_size=result.page_size,
            )
