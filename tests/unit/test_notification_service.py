"""NotificationService: list/mark-read/unread-count, and RBAC (FR-NOT-01)."""

from __future__ import annotations

from uuid import uuid4

import pytest

from retainx.core.pagination import PageRequest
from retainx.domain.enums import NotificationType, Role
from retainx.features.notifications.service import recipients_with_roles
from tests.harness import Harness


@pytest.fixture()
def harness() -> Harness:
    return Harness()


def _notify(harness: Harness, org_id, user_id, *, read: bool = False):  # noqa: ANN001
    with harness.uow_factory() as uow:
        harness.notification_writer.emit_in(
            uow.session,
            lambda _s: harness.notifications,
            org_id=org_id,
            user_id=user_id,
            notif_type=NotificationType.IMPORT_COMPLETED,
            title="Import done",
        )
        uow.commit()
    if read:
        notif = next(n for n in harness.notifications.rows if n.user_id == user_id)
        notif.read_at = harness.clock.now()


class TestListAndMarkRead:
    def test_list_returns_own_notifications_only(self, harness: Harness) -> None:
        org = harness.seed_org()
        member = harness.seed_member(org, role=Role.ANALYST)
        other = harness.seed_member(org, role=Role.ANALYST)
        ctx = harness.ctx_for(member)
        _notify(harness, org.id, member.id)
        _notify(harness, org.id, other.id)

        page = harness.notification_service.list_notifications(ctx, PageRequest())
        assert page.total == 1
        assert page.items[0].title == "Import done"

    def test_unread_only_filter(self, harness: Harness) -> None:
        org = harness.seed_org()
        member = harness.seed_member(org, role=Role.ANALYST)
        ctx = harness.ctx_for(member)
        _notify(harness, org.id, member.id, read=True)
        _notify(harness, org.id, member.id)

        all_page = harness.notification_service.list_notifications(ctx, PageRequest())
        unread_page = harness.notification_service.list_notifications(
            ctx, PageRequest(), unread_only=True
        )
        assert all_page.total == 2
        assert unread_page.total == 1

    def test_unread_count(self, harness: Harness) -> None:
        org = harness.seed_org()
        member = harness.seed_member(org, role=Role.ANALYST)
        ctx = harness.ctx_for(member)
        _notify(harness, org.id, member.id)
        _notify(harness, org.id, member.id)

        assert harness.notification_service.unread_count(ctx) == 2

    def test_mark_read_only_affects_owned_unread_notifications(self, harness: Harness) -> None:
        org = harness.seed_org()
        member = harness.seed_member(org, role=Role.ANALYST)
        other = harness.seed_member(org, role=Role.ANALYST)
        ctx = harness.ctx_for(member)
        _notify(harness, org.id, member.id)
        _notify(harness, org.id, other.id)
        mine = next(n for n in harness.notifications.rows if n.user_id == member.id)
        theirs = next(n for n in harness.notifications.rows if n.user_id == other.id)

        count = harness.notification_service.mark_read(ctx, [mine.id, theirs.id, uuid4()])

        assert count == 1
        assert harness.notification_service.unread_count(ctx) == 0

    def test_every_role_can_view_own_notifications(self, harness: Harness) -> None:
        org = harness.seed_org()
        for role in Role:
            ctx = harness.ctx_for(harness.seed_member(org, role=role))
            # Must not raise for any role.
            harness.notification_service.list_notifications(ctx, PageRequest())


def test_recipients_with_roles_filters_by_role_and_active(harness: Harness) -> None:
    org = harness.seed_org()
    admin = harness.seed_member(org, role=Role.ADMIN)
    analyst = harness.seed_member(org, role=Role.ANALYST)
    harness.seed_member(org, role=Role.EXECUTIVE)

    recipients = recipients_with_roles(harness.users, org.id, (Role.ADMIN, Role.ANALYST))

    assert set(recipients) == {admin.id, analyst.id}
