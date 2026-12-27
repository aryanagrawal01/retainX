"""Test data builders shared by unit and integration suites."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

from retainx.domain.entities import Organization, User
from retainx.domain.enums import Role
from retainx.features.auth.passwords import hash_password

# One bcrypt hash computed per test session; bcrypt at cost 12 is ~250ms per
# call, so seeded users share this hash instead of hashing per test.
KNOWN_PASSWORD = "Sup3rSecret!Pass"
KNOWN_PASSWORD_HASH = hash_password(KNOWN_PASSWORD, rounds=12)

# Anchored to real "now" (captured once at import) rather than a hardcoded
# calendar date: the FixedClock drives session expires_at, but PyJWT validates
# the token's `exp` against the wall clock, so the two must stay aligned or a
# freshly minted token reads as already expired. Relative advancement — what
# the expiry/lockout tests actually assert — is unaffected.
FIXED_NOW = datetime.now(UTC).replace(microsecond=0)


def unique_email(prefix: str = "user") -> str:
    return f"{prefix}-{uuid4().hex[:10]}@example.com"


def unique_org_name(prefix: str = "Acme") -> str:
    return f"{prefix} {uuid4().hex[:8]}"


def make_org(name: str | None = None) -> Organization:
    org_name = name or unique_org_name()
    return Organization(
        id=uuid4(),
        name=org_name,
        slug=f"{org_name.lower().replace(' ', '-')}-{uuid4().hex[:6]}",
        currency="USD",
        timezone="UTC",
        fiscal_year_start=1,
        is_active=True,
    )


def make_user(
    org_id: UUID,
    role: Role = Role.ANALYST,
    email: str | None = None,
    *,
    is_active: bool = True,
    full_name: str = "Test User",
) -> User:
    return User(
        id=uuid4(),
        org_id=org_id,
        email=email or unique_email(),
        password_hash=KNOWN_PASSWORD_HASH,
        full_name=full_name,
        role=role,
        is_active=is_active,
        failed_login_count=0,
    )
