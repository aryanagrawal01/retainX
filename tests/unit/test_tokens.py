from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from retainx.core.exceptions import SessionExpiredError
from retainx.domain.enums import Role
from retainx.features.auth.tokens import (
    SessionClaims,
    decode_session_token,
    encode_session_token,
    generate_opaque_token,
    hash_token,
)

SECRET = "token-test-secret-0123456789-0123456789"
OTHER_SECRET = "other-secret-0123456789-0123456789-xx"


def _claims(expires_delta: timedelta = timedelta(hours=12)) -> SessionClaims:
    now = datetime.now(UTC)
    return SessionClaims(
        user_id=uuid4(),
        org_id=uuid4(),
        role=Role.ANALYST,
        session_id=uuid4(),
        issued_at=now,
        expires_at=now + expires_delta,
    )


def test_encode_decode_roundtrip() -> None:
    claims = _claims()
    decoded = decode_session_token(encode_session_token(claims, SECRET), SECRET)
    assert decoded.user_id == claims.user_id
    assert decoded.org_id == claims.org_id
    assert decoded.role is Role.ANALYST
    assert decoded.session_id == claims.session_id
    assert decoded.expires_at.tzinfo is not None


def test_expired_token_rejected() -> None:
    token = encode_session_token(_claims(expires_delta=timedelta(seconds=-5)), SECRET)
    with pytest.raises(SessionExpiredError):
        decode_session_token(token, SECRET)


def test_wrong_secret_rejected() -> None:
    token = encode_session_token(_claims(), SECRET)
    with pytest.raises(SessionExpiredError):
        decode_session_token(token, OTHER_SECRET)


def test_tampered_token_rejected() -> None:
    token = encode_session_token(_claims(), SECRET)
    header, payload, signature = token.split(".")
    tampered = f"{header}.{payload[:-2]}Ab.{signature}"
    with pytest.raises(SessionExpiredError):
        decode_session_token(tampered, SECRET)


def test_garbage_token_rejected() -> None:
    with pytest.raises(SessionExpiredError):
        decode_session_token("definitely-not-a-jwt", SECRET)


def test_opaque_tokens_are_unique_and_hashing_is_stable() -> None:
    token_a, token_b = generate_opaque_token(), generate_opaque_token()
    assert token_a != token_b
    assert hash_token(token_a) == hash_token(token_a)
    assert hash_token(token_a) != hash_token(token_b)
    assert len(hash_token(token_a)) == 64  # sha256 hex
