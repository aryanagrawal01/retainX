"""AuthService: registration, login, lockout, sessions, invitations.

Implements FR-AUTH-01..07 and section 17.1. Every auth event writes an audit
row; failures that abort the use-case transaction audit via the detached
writer so the trail survives the rollback.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from functools import lru_cache
from uuid import uuid4

from sqlalchemy.orm import Session

from retainx.config.settings import Settings
from retainx.core.auth_context import AuthContext
from retainx.core.exceptions import (
    AccountLockedError,
    InvalidCredentialsError,
    SessionExpiredError,
    ValidationError,
)
from retainx.core.text import normalize_email, slugify
from retainx.core.time import Clock
from retainx.domain.entities import Organization, User, UserSession
from retainx.domain.enums import Role
from retainx.domain.interfaces.repositories import (
    InvitationRepository,
    OrganizationRepository,
    SessionRepository,
    UserRepository,
)
from retainx.domain.interfaces.uow import UnitOfWork, UnitOfWorkFactory
from retainx.features.audit.actions import AuditAction
from retainx.features.audit.service import AuditWriter
from retainx.features.auth.passwords import hash_password, validate_password_policy, verify_password
from retainx.features.auth.schemas import (
    AcceptInviteRequest,
    AuthResult,
    ChangePasswordRequest,
    LoginRequest,
    RegisterOrgRequest,
    UserDTO,
)
from retainx.features.auth.tokens import (
    SessionClaims,
    decode_session_token,
    encode_session_token,
    hash_token,
)
from retainx.features.organization.schemas import OrganizationDTO

MAX_FAILED_LOGINS = 5
LOCKOUT_MINUTES = 15
_SLUG_ATTEMPTS = 50


@lru_cache(maxsize=1)
def _dummy_hash() -> str:
    """Verified against when the account does not exist, so response timing
    does not reveal whether an email is registered."""
    return hash_password("invalid-password-placeholder", rounds=12)


class AuthService:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        orgs: Callable[[Session], OrganizationRepository],
        users: Callable[[Session], UserRepository],
        sessions: Callable[[Session], SessionRepository],
        invitations: Callable[[Session], InvitationRepository],
        audit: AuditWriter,
        settings: Settings,
        clock: Clock,
    ) -> None:
        self._uow_factory = uow_factory
        self._orgs = orgs
        self._users = users
        self._sessions = sessions
        self._invitations = invitations
        self._audit = audit
        self._settings = settings
        self._clock = clock

    # --- Registration --------------------------------------------------------

    def register_organization(self, req: RegisterOrgRequest) -> AuthResult:
        """UC-01: create org + first Admin, and log them in (FR-ORG-01)."""
        validate_password_policy(req.password)
        email = normalize_email(req.email)
        with self._uow_factory() as uow:
            users = self._users(uow.session)
            if users.get_by_email_global(email) is not None:
                raise ValidationError("This email is already registered")

            orgs = self._orgs(uow.session)
            # Defaults are set explicitly: services construct complete
            # aggregates rather than relying on flush-time column defaults.
            org = Organization(
                id=uuid4(),
                name=req.organization_name,
                slug=self._unique_slug(orgs, req.organization_name),
                currency="USD",
                timezone="UTC",
                fiscal_year_start=1,
                is_active=True,
            )
            orgs.add(org)

            now = self._clock.now()
            user = User(
                id=uuid4(),
                org_id=org.id,
                email=email,
                password_hash=hash_password(req.password, self._settings.bcrypt_rounds),
                full_name=req.full_name,
                role=Role.ADMIN,
                is_active=True,
                failed_login_count=0,
                last_login_at=now,
            )
            users.add(user)

            token = self._open_session(uow, user, now)
            self._audit.record_in(
                uow.session,
                org_id=org.id,
                actor_id=user.id,
                action=AuditAction.ORG_CREATED,
                entity_type="organization",
                entity_id=org.id,
            )
            self._audit.record_in(
                uow.session,
                org_id=org.id,
                actor_id=user.id,
                action=AuditAction.USER_REGISTERED,
                entity_type="user",
                entity_id=user.id,
            )
            self._audit.record_in(
                uow.session,
                org_id=org.id,
                actor_id=user.id,
                action=AuditAction.USER_LOGIN,
                entity_type="user",
                entity_id=user.id,
            )
            uow.commit()
            return AuthResult(
                token=token,
                user=UserDTO.from_entity(user),
                organization=OrganizationDTO.from_entity(org),
            )

    def accept_invitation(self, req: AcceptInviteRequest) -> AuthResult:
        """UC-02 (invitee side): join the inviting org with the invited role."""
        validate_password_policy(req.password)
        invalid = ValidationError("This invitation is invalid, used, or expired")
        with self._uow_factory() as uow:
            invitations = self._invitations(uow.session)
            invitation = invitations.get_by_token_hash_global(hash_token(req.token))
            now = self._clock.now()
            if (
                invitation is None
                or invitation.accepted_at is not None
                or now >= invitation.expires_at
            ):
                raise invalid

            org = self._orgs(uow.session).get(invitation.org_id)
            if org is None or not org.is_active:
                raise invalid

            users = self._users(uow.session)
            if users.get_by_email_global(invitation.email) is not None:
                raise ValidationError("This email is already registered")

            user = User(
                id=uuid4(),
                org_id=org.id,
                email=invitation.email,
                password_hash=hash_password(req.password, self._settings.bcrypt_rounds),
                full_name=req.full_name,
                role=invitation.role,
                is_active=True,
                failed_login_count=0,
                last_login_at=now,
            )
            users.add(user)
            invitation.accepted_at = now

            token = self._open_session(uow, user, now)
            self._audit.record_in(
                uow.session,
                org_id=org.id,
                actor_id=user.id,
                action=AuditAction.USER_JOINED,
                entity_type="user",
                entity_id=user.id,
                detail={"invitation_id": str(invitation.id), "role": user.role.value},
            )
            self._audit.record_in(
                uow.session,
                org_id=org.id,
                actor_id=user.id,
                action=AuditAction.USER_LOGIN,
                entity_type="user",
                entity_id=user.id,
            )
            uow.commit()
            return AuthResult(
                token=token,
                user=UserDTO.from_entity(user),
                organization=OrganizationDTO.from_entity(org),
            )

    # --- Login / logout ------------------------------------------------------

    def login(self, req: LoginRequest) -> AuthResult:
        email = normalize_email(req.email)
        with self._uow_factory() as uow:
            users = self._users(uow.session)
            user = users.get_by_email_global(email)
            now = self._clock.now()

            if user is None:
                verify_password(req.password, _dummy_hash())  # equalize timing
                raise InvalidCredentialsError("Invalid email or password")

            # An expired lock clears on the next attempt (FR-AUTH-04).
            if user.locked_until is not None and now >= user.locked_until:
                user.locked_until = None
                user.failed_login_count = 0

            if user.locked_until is not None:
                self._audit.record_detached(
                    org_id=user.org_id,
                    actor_id=user.id,
                    action=AuditAction.USER_LOGIN_LOCKED,
                    entity_type="user",
                    entity_id=user.id,
                )
                raise AccountLockedError(user.locked_until.isoformat())

            if not verify_password(req.password, user.password_hash) or not user.is_active:
                self._register_failure(uow, user, now, inactive=not user.is_active)
                raise InvalidCredentialsError("Invalid email or password")

            user.failed_login_count = 0
            user.locked_until = None
            user.last_login_at = now
            org = self._orgs(uow.session).get(user.org_id)
            if org is None or not org.is_active:
                raise InvalidCredentialsError("Invalid email or password")

            token = self._open_session(uow, user, now)
            self._audit.record_in(
                uow.session,
                org_id=user.org_id,
                actor_id=user.id,
                action=AuditAction.USER_LOGIN,
                entity_type="user",
                entity_id=user.id,
            )
            uow.commit()
            return AuthResult(
                token=token,
                user=UserDTO.from_entity(user),
                organization=OrganizationDTO.from_entity(org),
            )

    def logout(self, ctx: AuthContext) -> None:
        with self._uow_factory() as uow:
            session_row = self._sessions(uow.session).get_global(ctx.session_id)
            if session_row is None or session_row.org_id != ctx.org_id:
                return  # already gone; logout is idempotent
            if session_row.revoked_at is None:
                session_row.revoked_at = self._clock.now()
            self._audit.record_in(
                uow.session,
                org_id=ctx.org_id,
                actor_id=ctx.user_id,
                action=AuditAction.USER_LOGOUT,
                entity_type="user",
                entity_id=ctx.user_id,
            )
            uow.commit()

    # --- Session verification ------------------------------------------------

    def verify_session(self, token: str) -> AuthContext:
        """Verify JWT signature/expiry AND the server-side session row
        (revocation, idle timeout, user still active). FR-AUTH-03/07."""
        claims = decode_session_token(token, self._settings.jwt_secret.get_secret_value())
        expired = SessionExpiredError("Session is no longer valid")
        with self._uow_factory() as uow:
            session_row = self._sessions(uow.session).get_global(claims.session_id)
            if (
                session_row is None
                or session_row.revoked_at is not None
                or session_row.token_hash != hash_token(token)
            ):
                raise expired

            now = self._clock.now()
            if now >= session_row.expires_at:
                raise expired

            idle_limit = timedelta(minutes=self._settings.session_idle_minutes)
            if now - session_row.last_seen_at > idle_limit:
                session_row.revoked_at = now
                uow.commit()
                raise expired

            user = self._users(uow.session).get(session_row.org_id, session_row.user_id)
            if user is None or not user.is_active:
                session_row.revoked_at = now
                uow.commit()
                raise expired

            session_row.last_seen_at = now
            uow.commit()
            return AuthContext(
                user_id=user.id,
                org_id=user.org_id,
                role=user.role,
                session_id=session_row.id,
            )

    # --- Password change -----------------------------------------------------

    def change_password(self, ctx: AuthContext, req: ChangePasswordRequest) -> None:
        """FR-AUTH-05: change invalidates every existing session."""
        validate_password_policy(req.new_password)
        with self._uow_factory() as uow:
            user = self._users(uow.session).get(ctx.org_id, ctx.user_id)
            if user is None or not verify_password(req.current_password, user.password_hash):
                raise InvalidCredentialsError("Current password is incorrect")
            user.password_hash = hash_password(req.new_password, self._settings.bcrypt_rounds)
            now = self._clock.now()
            revoked = self._sessions(uow.session).revoke_all_for_user(ctx.org_id, ctx.user_id, now)
            self._audit.record_in(
                uow.session,
                org_id=ctx.org_id,
                actor_id=ctx.user_id,
                action=AuditAction.USER_PASSWORD_CHANGED,
                entity_type="user",
                entity_id=ctx.user_id,
                detail={"sessions_revoked": revoked},
            )
            uow.commit()

    # --- Internals -----------------------------------------------------------

    def _register_failure(
        self, uow: UnitOfWork, user: User, now: datetime, *, inactive: bool
    ) -> None:
        """Record a failed attempt; lock at the threshold. Committed via a
        detached-style commit on this UoW because the caller raises after us."""
        user.failed_login_count += 1
        locked = user.failed_login_count >= MAX_FAILED_LOGINS
        if locked:
            user.locked_until = now + timedelta(minutes=LOCKOUT_MINUTES)
        self._audit.record_in(
            uow.session,
            org_id=user.org_id,
            actor_id=user.id,
            action=AuditAction.USER_LOGIN_LOCKED if locked else AuditAction.USER_LOGIN_FAILED,
            entity_type="user",
            entity_id=user.id,
            detail={"failed_count": user.failed_login_count, "inactive_account": inactive},
        )
        uow.commit()  # persist the counter even though login raises next

    def _open_session(self, uow: UnitOfWork, user: User, now: datetime) -> str:
        session_id = uuid4()
        expires_at = now + timedelta(hours=self._settings.session_absolute_hours)
        token = encode_session_token(
            SessionClaims(
                user_id=user.id,
                org_id=user.org_id,
                role=user.role,
                session_id=session_id,
                issued_at=now,
                expires_at=expires_at,
            ),
            self._settings.jwt_secret.get_secret_value(),
        )
        self._sessions(uow.session).add(
            UserSession(
                id=session_id,
                org_id=user.org_id,
                user_id=user.id,
                token_hash=hash_token(token),
                issued_at=now,
                expires_at=expires_at,
                last_seen_at=now,
            )
        )
        return token

    def _unique_slug(self, orgs: OrganizationRepository, name: str) -> str:
        base = slugify(name)
        slug = base
        for suffix in range(2, _SLUG_ATTEMPTS + 2):
            if orgs.get_by_slug(slug) is None:
                return slug
            slug = f"{base}-{suffix}"
        # Astronomically unlikely; guarantees termination all the same.
        return f"{base}-{uuid4().hex[:8]}"
