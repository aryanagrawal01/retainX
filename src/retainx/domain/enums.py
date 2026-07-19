"""Domain-wide enumerations.

Values are the exact strings persisted in PostgreSQL CHECK constraints
(ARCHITECTURE.md section 9), so they must never be renamed casually.
"""

from __future__ import annotations

from enum import StrEnum


class Role(StrEnum):
    """RBAC roles (FR-RBAC-01). Permission matrix: ARCHITECTURE.md section 17.3."""

    ADMIN = "admin"
    EXECUTIVE = "executive"
    ANALYST = "analyst"
    CAMPAIGN_MANAGER = "campaign_manager"
    READONLY = "readonly"


class Environment(StrEnum):
    """Runtime environment; controls log rendering and safety defaults."""

    DEV = "dev"
    TEST = "test"
    PROD = "prod"
