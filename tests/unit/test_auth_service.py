"""AuthService behavior: FR-AUTH-01..07 against in-memory fakes."""

from __future__ import annotations

from datetime import timedelta
from uuid import uuid4

import pytest

from retainx.core.exceptions import (
    AccountLockedError,
    InvalidCredentialsError,
    SessionExpiredError,
    ValidationError,
)
from retainx.domain.entities import Organization
from retainx.domain.enums import Role
from retainx.features.auth.schemas import (
    AcceptInviteRequest,
    ChangePasswordRequest,
    LoginRequest,
)
from retainx.features.auth.service import LOCKOUT_MINUTES, MAX_FAILED_LOGINS
from retainx.features.organization.schemas import InviteUserRequest
from tests.factories import KNOWN_PASSWORD, unique_email
from tests.harness import Harness


@pytest.fixture()
def harness() -> Harness:
    return Harness()


def _login(harness: Harness, email: str, password: str = KNOWN_PASSWORD):  # noqa: ANN202
    return harness.auth.login(LoginRequest(email=email, password=password))


class TestRegistration:
    def test_creates_org_admin_session_and_audit_trail(self, harness: Harness) -> None:
        result = harness.register(org_name="Acme Corp")
        assert result.user.role is Role.ADMIN
        assert result.organization.slug == "acme-corp"

        ctx = harness.auth.verify_session(result.token)
        assert ctx.user_id == result.user.id
        assert ctx.role is Role.ADMIN

        actions = harness.audit_repo.actions_for(result.organization.id)
        assert actions == ["org.created", "user.registered", "user.login"]

    def test_email_is_normalized(self, harness: Harness) -> None:
        result = harness.register(email="  Mixed.Case@Example.COM ")
        assert result.user.email == "mixed.case@example.com"

    def test_duplicate_email_rejected_across_orgs(self, harness: Harness) -> None:
        email = unique_email()
        harness.register(email=email, org_name="First Org")
        with pytest.raises(ValidationError, match="already registered"):
            harness.register(email=email.upper(), org_name="Second Org")

    def test_weak_password_rejected_before_any_write(self, harness: Harness) -> None:
        with pytest.raises(ValidationError, match="10"):
            harness.register(password="short")
        assert harness.uow_factory.created == []

    def test_slug_collision_gets_suffix(self, harness: Harness) -> None:
        harness.orgs.add(Organization(id=uuid4(), name="X", slug="acme-corp"))
        result = harness.register(org_name="Acme Corp")
        assert result.organization.slug == "acme-corp-2"


class TestLoginAndLockout:
    def test_successful_login_resets_counter(self, harness: Harness) -> None:
        email = unique_email()
        harness.register(email=email)
        user = harness.users.get_by_email_global(email)
        assert user is not None
        user.failed_login_count = 3

        result = _login(harness, email)
        assert user.failed_login_count == 0
        assert user.last_login_at == harness.clock.now()
        assert harness.auth.verify_session(result.token).user_id == user.id

    def test_wrong_password_increments_counter_and_audits(self, harness: Harness) -> None:
        email = unique_email()
        org_id = harness.register(email=email).organization.id
        with pytest.raises(InvalidCredentialsError):
            _login(harness, email, password="wrong-password-1")
        user = harness.users.get_by_email_global(email)
        assert user is not None
        assert user.failed_login_count == 1
        assert harness.audit_repo.has_action(org_id, "user.login_failed")

    def test_fifth_failure_locks_account(self, harness: Harness) -> None:
        email = unique_email()
        org_id = harness.register(email=email).organization.id
        for _ in range(MAX_FAILED_LOGINS):
            with pytest.raises(InvalidCredentialsError):
                _login(harness, email, password="wrong-password-1")
        user = harness.users.get_by_email_global(email)
        assert user is not None
        assert user.locked_until == harness.clock.now() + timedelta(minutes=LOCKOUT_MINUTES)
        assert harness.audit_repo.has_action(org_id, "user.login_locked")

    def test_locked_account_rejects_even_correct_password(self, harness: Harness) -> None:
        email = unique_email()
        harness.register(email=email)
        for _ in range(MAX_FAILED_LOGINS):
            with pytest.raises(InvalidCredentialsError):
                _login(harness, email, password="wrong-password-1")
        with pytest.raises(AccountLockedError):
            _login(harness, email)  # correct password, still locked

    def test_lock_clears_after_window(self, harness: Harness) -> None:
        email = unique_email()
        harness.register(email=email)
        for _ in range(MAX_FAILED_LOGINS):
            with pytest.raises(InvalidCredentialsError):
                _login(harness, email, password="wrong-password-1")
        harness.clock.advance(timedelta(minutes=LOCKOUT_MINUTES + 1))
        result = _login(harness, email)
        user = harness.users.get_by_email_global(email)
        assert user is not None
        assert user.locked_until is None
        assert user.failed_login_count == 0
        assert harness.auth.verify_session(result.token)

    def test_unknown_email_rejected_without_audit(self, harness: Harness) -> None:
        with pytest.raises(InvalidCredentialsError):
            _login(harness, "nobody@example.com")
        assert harness.audit_repo.rows == []

    def test_inactive_user_cannot_login(self, harness: Harness) -> None:
        email = unique_email()
        harness.register(email=email)
        user = harness.users.get_by_email_global(email)
        assert user is not None
        user.is_active = False
        with pytest.raises(InvalidCredentialsError):
            _login(harness, email)


class TestSessions:
    def test_logout_revokes_session(self, harness: Harness) -> None:
        result = harness.register()
        ctx = harness.auth.verify_session(result.token)
        harness.auth.logout(ctx)
        with pytest.raises(SessionExpiredError):
            harness.auth.verify_session(result.token)
        assert harness.audit_repo.has_action(result.organization.id, "user.logout")

    def test_logout_is_idempotent(self, harness: Harness) -> None:
        result = harness.register()
        ctx = harness.auth.verify_session(result.token)
        harness.auth.logout(ctx)
        harness.auth.logout(ctx)  # second call must not raise

    def test_idle_timeout_revokes_session(self, harness: Harness) -> None:
        result = harness.register()
        harness.clock.advance(timedelta(minutes=harness.settings.session_idle_minutes + 1))
        with pytest.raises(SessionExpiredError):
            harness.auth.verify_session(result.token)

    def test_activity_slides_idle_window(self, harness: Harness) -> None:
        result = harness.register()
        for _ in range(3):  # 3 x 40min with activity stays alive; idle is 60min
            harness.clock.advance(timedelta(minutes=40))
            harness.auth.verify_session(result.token)

    def test_absolute_expiry(self, harness: Harness) -> None:
        result = harness.register()
        # Keep the session "active" past the absolute lifetime: sliding
        # activity must NOT extend it.
        for _ in range(24):
            harness.clock.advance(timedelta(minutes=31))
            try:
                harness.auth.verify_session(result.token)
            except SessionExpiredError:
                break
        else:
            pytest.fail("session outlived its absolute lifetime")

    def test_deactivated_user_session_dies_on_next_request(self, harness: Harness) -> None:
        result = harness.register()
        user = harness.users.get_by_email_global(result.user.email)
        assert user is not None
        user.is_active = False
        with pytest.raises(SessionExpiredError):
            harness.auth.verify_session(result.token)

    def test_garbage_token_rejected(self, harness: Harness) -> None:
        with pytest.raises(SessionExpiredError):
            harness.auth.verify_session("not-a-token")


class TestChangePassword:
    def test_wrong_current_password_rejected(self, harness: Harness) -> None:
        result = harness.register()
        ctx = harness.auth.verify_session(result.token)
        with pytest.raises(InvalidCredentialsError):
            harness.auth.change_password(
                ctx,
                ChangePasswordRequest(
                    current_password="wrong-password-1", new_password="NewSecret!Pass1"
                ),
            )

    def test_change_revokes_all_sessions_and_new_password_works(self, harness: Harness) -> None:
        email = unique_email()
        result = harness.register(email=email)
        ctx = harness.auth.verify_session(result.token)
        harness.auth.change_password(
            ctx,
            ChangePasswordRequest(current_password=KNOWN_PASSWORD, new_password="NewSecret!Pass1"),
        )
        with pytest.raises(SessionExpiredError):
            harness.auth.verify_session(result.token)  # FR-AUTH-05
        with pytest.raises(InvalidCredentialsError):
            _login(harness, email)  # old password dead
        assert harness.auth.verify_session(_login(harness, email, password="NewSecret!Pass1").token)
        assert harness.audit_repo.has_action(result.organization.id, "user.password_changed")


class TestInvitations:
    @staticmethod
    def _invite(harness: Harness, role: Role = Role.ANALYST) -> tuple[str, str]:
        """Register an admin, create an invitation; return (org_id_str, token)."""
        admin = harness.register()
        ctx = harness.auth.verify_session(admin.token)
        invitation = harness.org_service.invite_user(
            ctx, InviteUserRequest(email=unique_email("invitee"), role=role)
        )
        assert invitation.token is not None
        return str(admin.organization.id), invitation.token

    def test_accept_creates_user_with_invited_role(self, harness: Harness) -> None:
        org_id, token = self._invite(harness, role=Role.CAMPAIGN_MANAGER)
        result = harness.auth.accept_invitation(
            AcceptInviteRequest(token=token, full_name="New Member", password=KNOWN_PASSWORD)
        )
        assert result.user.role is Role.CAMPAIGN_MANAGER
        assert str(result.organization.id) == org_id
        ctx = harness.auth.verify_session(result.token)
        assert ctx.role is Role.CAMPAIGN_MANAGER
        assert harness.audit_repo.has_action(result.organization.id, "user.joined")

    def test_token_cannot_be_reused(self, harness: Harness) -> None:
        _, token = self._invite(harness)
        harness.auth.accept_invitation(
            AcceptInviteRequest(token=token, full_name="First", password=KNOWN_PASSWORD)
        )
        with pytest.raises(ValidationError, match="invalid"):
            harness.auth.accept_invitation(
                AcceptInviteRequest(token=token, full_name="Second", password=KNOWN_PASSWORD)
            )

    def test_expired_invitation_rejected(self, harness: Harness) -> None:
        _, token = self._invite(harness)
        harness.clock.advance(timedelta(days=8))  # expiry is 7 days
        with pytest.raises(ValidationError, match="invalid"):
            harness.auth.accept_invitation(
                AcceptInviteRequest(token=token, full_name="Late", password=KNOWN_PASSWORD)
            )

    def test_unknown_token_rejected(self, harness: Harness) -> None:
        with pytest.raises(ValidationError, match="invalid"):
            harness.auth.accept_invitation(
                AcceptInviteRequest(
                    token="never-issued", full_name="Nobody", password=KNOWN_PASSWORD
                )
            )
