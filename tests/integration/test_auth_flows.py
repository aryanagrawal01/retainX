"""End-to-end auth flows against real PostgreSQL (M2 exit criteria).

Time-independent flows share the session container; expiry/lockout-window
flows use a per-test container with a controllable clock.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy.exc import IntegrityError

from retainx.app.container import Container
from retainx.app.facade import AppFacade
from retainx.core.auth_context import AuthContext
from retainx.core.exceptions import (
    AccountLockedError,
    InvalidCredentialsError,
    SessionExpiredError,
    ValidationError,
)
from retainx.core.pagination import PageRequest
from retainx.core.time import FixedClock
from retainx.domain.entities import User
from retainx.domain.enums import Role
from retainx.features.auth.schemas import (
    AcceptInviteRequest,
    AuthResult,
    ChangePasswordRequest,
    LoginRequest,
    RegisterOrgRequest,
)
from retainx.features.organization.schemas import InviteUserRequest
from tests.factories import KNOWN_PASSWORD, unique_email, unique_org_name

pytestmark = pytest.mark.integration


def _register(facade: AppFacade, email: str | None = None) -> tuple[AuthResult, AuthContext]:
    result = facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=email or unique_email("flow"),
            password=KNOWN_PASSWORD,
            full_name="Flow Admin",
        )
    )
    return result, facade.verify_session(result.token)


def test_register_login_logout_roundtrip(app_facade: AppFacade) -> None:
    email = unique_email("flow")
    result, ctx = _register(app_facade, email=email)
    assert ctx.role is Role.ADMIN

    # Audit rows for every auth event (M2 exit criterion).
    actions = {e.action for e in app_facade.list_audit_logs(ctx, PageRequest(page_size=50)).items}
    assert {"org.created", "user.registered", "user.login"} <= actions

    login = app_facade.login(LoginRequest(email=email, password=KNOWN_PASSWORD))
    login_ctx = app_facade.verify_session(login.token)

    app_facade.logout(login_ctx)
    with pytest.raises(SessionExpiredError):
        app_facade.verify_session(login.token)
    actions = {e.action for e in app_facade.list_audit_logs(ctx, PageRequest(page_size=50)).items}
    assert "user.logout" in actions


def test_lockout_after_five_failures_is_persisted(app_facade: AppFacade) -> None:
    email = unique_email("lock")
    _, ctx = _register(app_facade, email=email)
    for _ in range(5):
        with pytest.raises(InvalidCredentialsError):
            app_facade.login(LoginRequest(email=email, password="wrong-password-1"))
    with pytest.raises(AccountLockedError):
        app_facade.login(LoginRequest(email=email, password=KNOWN_PASSWORD))

    actions = [e.action for e in app_facade.list_audit_logs(ctx, PageRequest(page_size=50)).items]
    assert actions.count("user.login_failed") >= 4
    assert "user.login_locked" in actions


def test_lock_clears_after_window(clocked_container: tuple[Container, FixedClock]) -> None:
    container, clock = clocked_container
    facade = AppFacade(container)
    email = unique_email("lockwin")
    _register(facade, email=email)
    for _ in range(5):
        with pytest.raises(InvalidCredentialsError):
            facade.login(LoginRequest(email=email, password="wrong-password-1"))
    clock.advance(timedelta(minutes=16))
    result = facade.login(LoginRequest(email=email, password=KNOWN_PASSWORD))
    assert facade.verify_session(result.token)


def test_idle_expiry_revokes_session(clocked_container: tuple[Container, FixedClock]) -> None:
    container, clock = clocked_container
    facade = AppFacade(container)
    result, _ = _register(facade)
    clock.advance(timedelta(minutes=61))
    with pytest.raises(SessionExpiredError):
        facade.verify_session(result.token)


def test_absolute_expiry_despite_activity(
    clocked_container: tuple[Container, FixedClock],
) -> None:
    container, clock = clocked_container
    facade = AppFacade(container)
    result, _ = _register(facade)
    with pytest.raises(SessionExpiredError):
        for _ in range(30):  # 30 x 30min = 15h of continuous activity
            clock.advance(timedelta(minutes=30))
            facade.verify_session(result.token)


def test_change_password_revokes_sessions_and_rotates_credential(
    app_facade: AppFacade,
) -> None:
    email = unique_email("pw")
    result, ctx = _register(app_facade, email=email)
    app_facade.change_password(
        ctx, ChangePasswordRequest(current_password=KNOWN_PASSWORD, new_password="Fresh!Passw0rd")
    )
    with pytest.raises(SessionExpiredError):
        app_facade.verify_session(result.token)
    with pytest.raises(InvalidCredentialsError):
        app_facade.login(LoginRequest(email=email, password=KNOWN_PASSWORD))
    relogin = app_facade.login(LoginRequest(email=email, password="Fresh!Passw0rd"))
    new_ctx = app_facade.verify_session(relogin.token)
    actions = {
        e.action for e in app_facade.list_audit_logs(new_ctx, PageRequest(page_size=50)).items
    }
    assert "user.password_changed" in actions


def test_invitation_flow_and_reuse_rejection(app_facade: AppFacade) -> None:
    result, ctx = _register(app_facade)
    invitation = app_facade.invite_user(
        ctx, InviteUserRequest(email=unique_email("member"), role=Role.CAMPAIGN_MANAGER)
    )
    assert invitation.token is not None

    joined = app_facade.accept_invitation(
        AcceptInviteRequest(token=invitation.token, full_name="New Member", password=KNOWN_PASSWORD)
    )
    member_ctx = app_facade.verify_session(joined.token)
    assert member_ctx.role is Role.CAMPAIGN_MANAGER
    assert member_ctx.org_id == ctx.org_id

    with pytest.raises(ValidationError):
        app_facade.accept_invitation(
            AcceptInviteRequest(
                token=invitation.token, full_name="Copycat", password=KNOWN_PASSWORD
            )
        )


def test_invitation_expires(clocked_container: tuple[Container, FixedClock]) -> None:
    container, clock = clocked_container
    facade = AppFacade(container)
    _, ctx = _register(facade)
    invitation = facade.invite_user(
        ctx, InviteUserRequest(email=unique_email("late"), role=Role.ANALYST)
    )
    assert invitation.token is not None
    clock.advance(timedelta(days=8))
    with pytest.raises(ValidationError):
        facade.accept_invitation(
            AcceptInviteRequest(token=invitation.token, full_name="Late", password=KNOWN_PASSWORD)
        )


def test_deactivation_takes_effect_on_next_request(app_facade: AppFacade) -> None:
    _, admin_ctx = _register(app_facade)
    invitation = app_facade.invite_user(
        admin_ctx, InviteUserRequest(email=unique_email("victim"), role=Role.READONLY)
    )
    assert invitation.token is not None
    joined = app_facade.accept_invitation(
        AcceptInviteRequest(token=invitation.token, full_name="Member", password=KNOWN_PASSWORD)
    )
    member_ctx = app_facade.verify_session(joined.token)

    app_facade.deactivate_user(admin_ctx, member_ctx.user_id)
    with pytest.raises(SessionExpiredError):
        app_facade.verify_session(joined.token)  # FR-AUTH-07


def test_duplicate_email_rejected_at_service_and_database(
    app_facade: AppFacade, app_container: Container
) -> None:
    email = unique_email("dup")
    result, _ = _register(app_facade, email=email)
    with pytest.raises(ValidationError):
        _register(app_facade, email=email)

    # Defense in depth: the DB unique constraint also holds.
    with app_container.unit_of_work() as uow:
        uow.session.add(
            User(
                org_id=result.organization.id,
                email=email,
                password_hash="x",
                full_name="Clone",
                role=Role.READONLY,
            )
        )
        with pytest.raises(IntegrityError):
            uow.commit()
