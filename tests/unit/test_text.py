from __future__ import annotations

import pytest

from retainx.core.text import normalize_email, slugify


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Acme Corp", "acme-corp"),
        ("  Acme   Corp!  ", "acme-corp"),
        ("Café Müller GmbH", "cafe-muller-gmbh"),
        ("ACME", "acme"),
        ("---", "org"),
        ("日本語のみ", "org"),
    ],
)
def test_slugify(raw: str, expected: str) -> None:
    assert slugify(raw) == expected


def test_slugify_respects_max_length() -> None:
    slug = slugify("word " * 40, max_length=20)
    assert len(slug) <= 20
    assert not slug.endswith("-")


def test_normalize_email() -> None:
    assert normalize_email("  Dan.CSM@Example.COM ") == "dan.csm@example.com"
