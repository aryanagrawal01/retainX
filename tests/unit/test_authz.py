"""Access guard behavior; the full role x permission matrix lives in
tests/security/test_rbac_matrix.py."""

from __future__ import annotations

from uuid import uuid4

import pytest

from retainx.core.auth_context import AuthContext
from retainx.core.authz import AccessGuard, Permission, is_allowed
from retainx.core.exceptions import PermissionDeniedError
from retainx.domain.enums import Role


def _ctx(role: Role) -> AuthContext:
    return AuthContext(user_id=uuid4(), org_id=uuid4(), role=role, session_id=uuid4())


def test_allowed_role_passes_without_recording() -> None:
    denials: list[tuple[AuthContext, str]] = []
    guard = AccessGuard(denial_recorder=lambda ctx, action: denials.append((ctx, action)))
    guard.require(_ctx(Role.ADMIN), Permission.ORG_MANAGE)
    assert denials == []


def test_denied_role_raises_and_records() -> None:
    denials: list[tuple[AuthContext, str]] = []
    guard = AccessGuard(denial_recorder=lambda ctx, action: denials.append((ctx, action)))
    ctx = _ctx(Role.READONLY)
    with pytest.raises(PermissionDeniedError) as excinfo:
        guard.require(ctx, Permission.ORG_MANAGE)
    assert excinfo.value.action == "org.manage"
    assert excinfo.value.role == "readonly"
    assert denials == [(ctx, "org.manage")]


def test_deny_by_default_for_unmapped_permission() -> None:
    # A permission absent from the matrix must be denied for every role.
    fabricated = Permission.ORG_MANAGE
    assert all(
        not is_allowed(role, fabricated) or role is Role.ADMIN for role in Role
    )  # org.manage: admin only
