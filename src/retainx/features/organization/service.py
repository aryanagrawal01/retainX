"""OrganizationService: profile, members, roles, invitations (FR-ORG, FR-RBAC).

Invariants enforced here:
- an organization always keeps at least one active Admin;
- users cannot change their own role or deactivate themselves;
- deactivation revokes the target's sessions (effective next request,
  FR-AUTH-07).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from retainx.core.auth_context import AuthContext
from retainx.core.authz import AccessGuard, Permission
from retainx.core.exceptions import NotFoundError, ValidationError
from retainx.core.pagination import Page, PageRequest
from retainx.core.text import normalize_email
from retainx.core.time import Clock
from retainx.domain.entities import Invitation, Organization
from retainx.domain.enums import Role
from retainx.domain.interfaces.repositories import (
    InvitationRepository,
    OrganizationRepository,
    SessionRepository,
    UserRepository,
)
from retainx.domain.interfaces.uow import UnitOfWorkFactory
from retainx.features.audit.actions import AuditAction
from retainx.features.audit.service import AuditWriter
from retainx.features.auth.schemas import UserDTO
from retainx.features.auth.tokens import generate_opaque_token, hash_token
from retainx.features.organization.schemas import (
    InvitationDTO,
    InviteUserRequest,
    OrganizationDTO,
    UpdateOrgRequest,
)

INVITATION_EXPIRY_DAYS = 7


class OrganizationService:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        orgs: Callable[[Session], OrganizationRepository],
        users: Callable[[Session], UserRepository],
        sessions: Callable[[Session], SessionRepository],
        invitations: Callable[[Session], InvitationRepository],
        audit: AuditWriter,
        guard: AccessGuard,
        clock: Clock,
    ) -> None:
        self._uow_factory = uow_factory
        self._orgs = orgs
        self._users = users
        self._sessions = sessions
        self._invitations = invitations
        self._audit = audit
        self._guard = guard
        self._clock = clock

    # --- Profile -------------------------------------------------------------

    def get_org(self, ctx: AuthContext) -> OrganizationDTO:
        self._guard.require(ctx, Permission.ORG_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            return OrganizationDTO.from_entity(self._require_org(uow.session, ctx.org_id))

    def update_org(self, ctx: AuthContext, req: UpdateOrgRequest) -> OrganizationDTO:
        self._guard.require(ctx, Permission.ORG_MANAGE)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            org = self._require_org(uow.session, ctx.org_id)
            changes = req.model_dump(exclude_none=True)
            if not changes:
                raise ValidationError("Nothing to update")
            for field, value in changes.items():
                setattr(org, field, value)
            self._audit.record_in(
                uow.session,
                org_id=ctx.org_id,
                actor_id=ctx.user_id,
                action=AuditAction.ORG_UPDATED,
                entity_type="organization",
                entity_id=ctx.org_id,
                detail={"fields": sorted(changes)},
            )
            uow.commit()
            return OrganizationDTO.from_entity(org)

    # --- Members -------------------------------------------------------------

    def list_users(self, ctx: AuthContext, page: PageRequest) -> Page[UserDTO]:
        self._guard.require(ctx, Permission.ORG_MANAGE)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            result = self._users(uow.session).list_page(ctx.org_id, page)
            return Page(
                items=tuple(UserDTO.from_entity(user) for user in result.items),
                total=result.total,
                page=result.page,
                page_size=result.page_size,
            )

    def invite_user(self, ctx: AuthContext, req: InviteUserRequest) -> InvitationDTO:
        """FR-ORG-02. The returned DTO carries the raw token exactly once;
        delivery to the invitee happens out-of-band in v1.0."""
        self._guard.require(ctx, Permission.ORG_MANAGE)
        email = normalize_email(req.email)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            if self._users(uow.session).get_by_email_global(email) is not None:
                raise ValidationError("A user with this email already exists")
            token = generate_opaque_token()
            invitation = Invitation(
                id=uuid4(),
                org_id=ctx.org_id,
                email=email,
                role=req.role,
                token_hash=hash_token(token),
                invited_by=ctx.user_id,
                expires_at=self._clock.now() + timedelta(days=INVITATION_EXPIRY_DAYS),
            )
            self._invitations(uow.session).add(invitation)
            self._audit.record_in(
                uow.session,
                org_id=ctx.org_id,
                actor_id=ctx.user_id,
                action=AuditAction.USER_INVITED,
                entity_type="invitation",
                entity_id=invitation.id,
                detail={"email": email, "role": req.role.value},
            )
            uow.commit()
            return InvitationDTO.from_entity(invitation, token=token)

    def set_user_role(self, ctx: AuthContext, user_id: UUID, role: Role) -> UserDTO:
        self._guard.require(ctx, Permission.ORG_MANAGE)
        if user_id == ctx.user_id:
            raise ValidationError("You cannot change your own role")
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            users = self._users(uow.session)
            target = users.get(ctx.org_id, user_id)
            if target is None:
                raise NotFoundError("User", str(user_id))
            if (
                target.role is Role.ADMIN
                and role is not Role.ADMIN
                and users.count_active_admins(ctx.org_id) <= 1
            ):
                raise ValidationError("An organization must keep at least one active admin")
            previous = target.role
            target.role = role
            self._audit.record_in(
                uow.session,
                org_id=ctx.org_id,
                actor_id=ctx.user_id,
                action=AuditAction.USER_ROLE_CHANGED,
                entity_type="user",
                entity_id=target.id,
                detail={"from": previous.value, "to": role.value},
            )
            uow.commit()
            return UserDTO.from_entity(target)

    def deactivate_user(self, ctx: AuthContext, user_id: UUID) -> None:
        self._guard.require(ctx, Permission.ORG_MANAGE)
        if user_id == ctx.user_id:
            raise ValidationError("You cannot deactivate your own account")
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            users = self._users(uow.session)
            target = users.get(ctx.org_id, user_id)
            if target is None:
                raise NotFoundError("User", str(user_id))
            if not target.is_active:
                raise ValidationError("User is already deactivated")
            if target.role is Role.ADMIN and users.count_active_admins(ctx.org_id) <= 1:
                raise ValidationError("An organization must keep at least one active admin")
            target.is_active = False
            revoked = self._sessions(uow.session).revoke_all_for_user(
                ctx.org_id, target.id, self._clock.now()
            )
            self._audit.record_in(
                uow.session,
                org_id=ctx.org_id,
                actor_id=ctx.user_id,
                action=AuditAction.USER_DEACTIVATED,
                entity_type="user",
                entity_id=target.id,
                detail={"sessions_revoked": revoked},
            )
            uow.commit()

    # --- Internals -----------------------------------------------------------

    def _require_org(self, session: Session, org_id: UUID) -> Organization:
        org = self._orgs(session).get(org_id)
        if org is None:
            raise NotFoundError("Organization", str(org_id))
        return org
