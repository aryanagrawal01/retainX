"""OrganizationService behavior: profile, members, invariants (FR-ORG)."""

from __future__ import annotations

from uuid import uuid4

import pytest

from retainx.core.exceptions import NotFoundError, PermissionDeniedError, ValidationError
from retainx.core.pagination import PageRequest
from retainx.domain.entities import UserSession
from retainx.domain.enums import Role
from retainx.features.organization.schemas import InviteUserRequest, UpdateOrgRequest
from tests.factories import FIXED_NOW
from tests.harness import Harness


@pytest.fixture()
def harness() -> Harness:
    return Harness()


class TestProfile:
    def test_any_role_can_view_org(self, harness: Harness) -> None:
        org = harness.seed_org()
        viewer = harness.seed_member(org, role=Role.READONLY)
        dto = harness.org_service.get_org(harness.ctx_for(viewer))
        assert dto.id == org.id

    def test_admin_updates_profile_with_audit(self, harness: Harness) -> None:
        org = harness.seed_org()
        admin = harness.seed_member(org, role=Role.ADMIN)
        dto = harness.org_service.update_org(
            harness.ctx_for(admin),
            UpdateOrgRequest(name="Renamed Co", currency="EUR", fiscal_year_start=4),
        )
        assert (dto.name, dto.currency, dto.fiscal_year_start) == ("Renamed Co", "EUR", 4)
        assert harness.audit_repo.has_action(org.id, "org.updated")

    def test_empty_update_rejected(self, harness: Harness) -> None:
        org = harness.seed_org()
        admin = harness.seed_member(org, role=Role.ADMIN)
        with pytest.raises(ValidationError, match="Nothing"):
            harness.org_service.update_org(harness.ctx_for(admin), UpdateOrgRequest())

    def test_non_admin_update_denied_and_audited(self, harness: Harness) -> None:
        org = harness.seed_org()
        analyst = harness.seed_member(org, role=Role.ANALYST)
        with pytest.raises(PermissionDeniedError):
            harness.org_service.update_org(
                harness.ctx_for(analyst), UpdateOrgRequest(name="Hacked Name")
            )
        assert harness.audit_repo.has_action(org.id, "permission.denied")


class TestInvite:
    def test_invite_returns_one_time_token(self, harness: Harness) -> None:
        org = harness.seed_org()
        admin = harness.seed_member(org, role=Role.ADMIN)
        invitation = harness.org_service.invite_user(
            harness.ctx_for(admin),
            InviteUserRequest(email="Invitee@Example.com", role=Role.EXECUTIVE),
        )
        assert invitation.token is not None
        assert invitation.email == "invitee@example.com"  # normalized
        assert invitation.role is Role.EXECUTIVE
        assert harness.audit_repo.has_action(org.id, "user.invited")

    def test_existing_user_email_rejected(self, harness: Harness) -> None:
        org = harness.seed_org()
        admin = harness.seed_member(org, role=Role.ADMIN)
        member = harness.seed_member(org, role=Role.ANALYST)
        with pytest.raises(ValidationError, match="already exists"):
            harness.org_service.invite_user(
                harness.ctx_for(admin), InviteUserRequest(email=member.email, role=Role.ANALYST)
            )


class TestMembers:
    def test_list_users_paginates(self, harness: Harness) -> None:
        org = harness.seed_org()
        admin = harness.seed_member(org, role=Role.ADMIN)
        for _ in range(4):
            harness.seed_member(org)
        page = harness.org_service.list_users(
            harness.ctx_for(admin), PageRequest(page=1, page_size=3)
        )
        assert page.total == 5
        assert len(page.items) == 3
        assert page.has_next

    def test_role_change_with_audit(self, harness: Harness) -> None:
        org = harness.seed_org()
        admin = harness.seed_member(org, role=Role.ADMIN)
        target = harness.seed_member(org, role=Role.ANALYST)
        dto = harness.org_service.set_user_role(
            harness.ctx_for(admin), target.id, Role.CAMPAIGN_MANAGER
        )
        assert dto.role is Role.CAMPAIGN_MANAGER
        assert harness.audit_repo.has_action(org.id, "user.role_changed")

    def test_cannot_change_own_role(self, harness: Harness) -> None:
        org = harness.seed_org()
        admin = harness.seed_member(org, role=Role.ADMIN)
        with pytest.raises(ValidationError, match="own role"):
            harness.org_service.set_user_role(harness.ctx_for(admin), admin.id, Role.ANALYST)

    def test_cannot_demote_last_active_admin(self, harness: Harness) -> None:
        # Realistic path to this guard: an admin whose account was since
        # deactivated still holds a not-yet-expired admin session (stale ctx)
        # and targets the only remaining active admin.
        org = harness.seed_org()
        last_admin = harness.seed_member(org, role=Role.ADMIN)
        stale_admin = harness.seed_member(org, role=Role.ADMIN)
        stale_admin.is_active = False
        with pytest.raises(ValidationError, match="at least one active admin"):
            harness.org_service.set_user_role(
                harness.ctx_for(stale_admin), last_admin.id, Role.ANALYST
            )

    def test_demoting_one_of_two_admins_is_allowed(self, harness: Harness) -> None:
        org = harness.seed_org()
        acting = harness.seed_member(org, role=Role.ADMIN)
        other = harness.seed_member(org, role=Role.ADMIN)
        dto = harness.org_service.set_user_role(harness.ctx_for(acting), other.id, Role.ANALYST)
        assert dto.role is Role.ANALYST

    def test_cross_org_target_is_not_found(self, harness: Harness) -> None:
        org_a, org_b = harness.seed_org(), harness.seed_org()
        admin_a = harness.seed_member(org_a, role=Role.ADMIN)
        target_b = harness.seed_member(org_b, role=Role.ANALYST)
        with pytest.raises(NotFoundError):
            harness.org_service.set_user_role(harness.ctx_for(admin_a), target_b.id, Role.EXECUTIVE)
        with pytest.raises(NotFoundError):
            harness.org_service.deactivate_user(harness.ctx_for(admin_a), target_b.id)


class TestDeactivation:
    def test_deactivate_revokes_sessions_and_audits(self, harness: Harness) -> None:
        org = harness.seed_org()
        admin = harness.seed_member(org, role=Role.ADMIN)
        target = harness.seed_member(org, role=Role.ANALYST)
        session_row = UserSession(
            id=uuid4(),
            org_id=org.id,
            user_id=target.id,
            token_hash="x" * 64,
            issued_at=FIXED_NOW,
            expires_at=FIXED_NOW,
            last_seen_at=FIXED_NOW,
        )
        harness.sessions.add(session_row)

        harness.org_service.deactivate_user(harness.ctx_for(admin), target.id)
        assert target.is_active is False
        assert session_row.revoked_at is not None
        assert harness.audit_repo.has_action(org.id, "user.deactivated")

    def test_cannot_deactivate_self(self, harness: Harness) -> None:
        org = harness.seed_org()
        admin = harness.seed_member(org, role=Role.ADMIN)
        with pytest.raises(ValidationError, match="own account"):
            harness.org_service.deactivate_user(harness.ctx_for(admin), admin.id)

    def test_cannot_deactivate_last_active_admin(self, harness: Harness) -> None:
        # Same stale-admin-session scenario as the demotion guard.
        org = harness.seed_org()
        last_admin = harness.seed_member(org, role=Role.ADMIN)
        stale_admin = harness.seed_member(org, role=Role.ADMIN)
        stale_admin.is_active = False
        with pytest.raises(ValidationError, match="at least one active admin"):
            harness.org_service.deactivate_user(harness.ctx_for(stale_admin), last_admin.id)

    def test_deactivating_one_of_two_admins_is_allowed(self, harness: Harness) -> None:
        org = harness.seed_org()
        acting = harness.seed_member(org, role=Role.ADMIN)
        other = harness.seed_member(org, role=Role.ADMIN)
        harness.org_service.deactivate_user(harness.ctx_for(acting), other.id)
        assert other.is_active is False

    def test_double_deactivation_rejected(self, harness: Harness) -> None:
        org = harness.seed_org()
        admin = harness.seed_member(org, role=Role.ADMIN)
        target = harness.seed_member(org, role=Role.ANALYST)
        harness.org_service.deactivate_user(harness.ctx_for(admin), target.id)
        with pytest.raises(ValidationError, match="already"):
            harness.org_service.deactivate_user(harness.ctx_for(admin), target.id)
