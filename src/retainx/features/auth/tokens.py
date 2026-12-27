"""JWT session tokens and opaque-token hashing (ARCHITECTURE.md section 17.1).

The JWT is paired with a server-side session row; ``sid`` links the two. The
JWT proves integrity and carries expiry; the row provides revocation.
"""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

import jwt

from retainx.core.exceptions import SessionExpiredError
from retainx.domain.enums import Role

_ALGORITHM = "HS256"


@dataclass(frozen=True, slots=True)
class SessionClaims:
    """Claims carried by a RetainX session JWT."""

    user_id: UUID
    org_id: UUID
    role: Role
    session_id: UUID
    issued_at: datetime
    expires_at: datetime


def encode_session_token(claims: SessionClaims, secret: str) -> str:
    payload = {
        "sub": str(claims.user_id),
        "org": str(claims.org_id),
        "role": claims.role.value,
        "sid": str(claims.session_id),
        "iat": int(claims.issued_at.timestamp()),
        "exp": int(claims.expires_at.timestamp()),
    }
    return jwt.encode(payload, secret, algorithm=_ALGORITHM)


def decode_session_token(token: str, secret: str) -> SessionClaims:
    """Verify signature and expiry; raise ``SessionExpiredError`` otherwise.

    ``iat`` is not validated against the clock: the authoritative expiry check
    is the token ``exp`` plus the server-side session row (verified with the
    injected clock in ``AuthService.verify_session``), so rejecting a token
    whose ``iat`` is marginally ahead of this node's clock would only add
    spurious failures under clock skew between instances.
    """
    try:
        payload = jwt.decode(token, secret, algorithms=[_ALGORITHM], options={"verify_iat": False})
        return SessionClaims(
            user_id=UUID(payload["sub"]),
            org_id=UUID(payload["org"]),
            role=Role(payload["role"]),
            session_id=UUID(payload["sid"]),
            issued_at=datetime.fromtimestamp(payload["iat"], tz=UTC),
            expires_at=datetime.fromtimestamp(payload["exp"], tz=UTC),
        )
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        raise SessionExpiredError("Session token is invalid or expired") from exc


def generate_opaque_token() -> str:
    """256-bit URL-safe token for invitations."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """SHA-256 hex digest; only hashes are persisted, never raw tokens."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
