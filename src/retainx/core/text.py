"""Text utilities shared across features."""

from __future__ import annotations

import re
import unicodedata

_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def slugify(value: str, max_length: int = 90) -> str:
    """URL-safe slug: ASCII-folded, lowercase, hyphen-separated.

    Returns ``"org"`` for input with no usable characters so callers always
    receive a non-empty slug.
    """
    folded = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    slug = _NON_ALNUM.sub("-", folded.lower()).strip("-")[:max_length].rstrip("-")
    return slug or "org"


def normalize_email(email: str) -> str:
    """Canonical form stored and compared everywhere (ADR-0003)."""
    return email.strip().lower()
