"""Password policy and bcrypt hashing (FR-AUTH-01, NFR-07)."""

from __future__ import annotations

import bcrypt

from retainx.core.exceptions import ValidationError

MIN_PASSWORD_LENGTH = 10
# bcrypt silently truncates input beyond 72 bytes; we reject instead.
MAX_PASSWORD_BYTES = 72


def validate_password_policy(password: str) -> None:
    """Raise ``ValidationError`` when the password violates policy."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValidationError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters")
    if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        raise ValidationError(f"Password must be at most {MAX_PASSWORD_BYTES} bytes")


def hash_password(password: str, rounds: int) -> str:
    """bcrypt hash with the configured work factor (>= 12 per NFR-07)."""
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=rounds)).decode("ascii")


def verify_password(password: str, password_hash: str) -> bool:
    """Constant-time verification; False on any malformed input."""
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("ascii"))
    except ValueError:
        return False
