from __future__ import annotations

import pytest

from retainx.core.exceptions import ValidationError
from retainx.features.auth.passwords import (
    hash_password,
    validate_password_policy,
    verify_password,
)
from tests.factories import KNOWN_PASSWORD, KNOWN_PASSWORD_HASH


def test_hash_roundtrip() -> None:
    assert verify_password(KNOWN_PASSWORD, KNOWN_PASSWORD_HASH)


def test_wrong_password_rejected() -> None:
    assert not verify_password("not-the-password", KNOWN_PASSWORD_HASH)


def test_hashes_are_salted() -> None:
    assert hash_password("SamePassword123", rounds=12) != hash_password(
        "SamePassword123", rounds=12
    )


def test_malformed_hash_is_false_not_crash() -> None:
    assert not verify_password("whatever", "not-a-bcrypt-hash")


def test_policy_rejects_short_passwords() -> None:
    with pytest.raises(ValidationError, match="10"):
        validate_password_policy("short")


def test_policy_rejects_over_72_bytes() -> None:
    with pytest.raises(ValidationError, match="72"):
        validate_password_policy("x" * 73)


def test_policy_accepts_valid_password() -> None:
    validate_password_policy(KNOWN_PASSWORD)  # must not raise
