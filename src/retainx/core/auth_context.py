"""Authenticated caller identity, threaded through every service call.

``org_id`` originates exclusively from a verified JWT/session — never from
client input. This is isolation layer 1 of 4 (ARCHITECTURE.md section 18).
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from retainx.domain.enums import Role


@dataclass(frozen=True, slots=True)
class AuthContext:
    """Immutable identity of the authenticated caller for one request."""

    user_id: UUID
    org_id: UUID
    role: Role
    session_id: UUID
