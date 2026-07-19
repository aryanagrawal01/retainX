from __future__ import annotations

import dataclasses
from uuid import uuid4

import pytest

from retainx.core.auth_context import AuthContext
from retainx.domain.enums import Role


def test_auth_context_is_immutable() -> None:
    ctx = AuthContext(user_id=uuid4(), org_id=uuid4(), role=Role.ANALYST, session_id=uuid4())
    with pytest.raises(dataclasses.FrozenInstanceError):
        ctx.role = Role.ADMIN  # type: ignore[misc]


def test_role_values_match_database_check_constraint() -> None:
    # These strings are persisted in the users.role CHECK constraint
    # (ARCHITECTURE.md section 9.1); renaming one is a schema migration.
    assert {r.value for r in Role} == {
        "admin",
        "executive",
        "analyst",
        "campaign_manager",
        "readonly",
    }
