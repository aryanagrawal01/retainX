"""Column mapping between source columns and canonical fields (FR-IMP-02).

A mapping is a ``dict[str, str]`` of ``source_column -> canonical_field``.
``suggest_mapping`` proposes one by normalized-name matching; ``validate_mapping``
enforces that every required field is covered and no field is targeted twice.
"""

from __future__ import annotations

import re

from retainx.core.exceptions import ValidationError
from retainx.features.imports.spec import EntitySpec

_NORMALIZE = re.compile(r"[^a-z0-9]+")

# Common source-header synonyms mapped to canonical field names.
_SYNONYMS: dict[str, str] = {
    "customerid": "external_customer_id",
    "customer": "external_customer_id",
    "externalid": "external_customer_id",
    "id": "external_customer_id",
    "accountid": "external_customer_id",
    "customername": "name",
    "fullname": "name",
    "emailaddress": "email",
    "monthlyrevenue": "mrr",
    "monthlyrecurringrevenue": "mrr",
    "revenue": "mrr",
    "signupdate": "signup_date",
    "joindate": "signup_date",
    "contractend": "contract_end_date",
    "renewaldate": "contract_end_date",
    "date": "occurred_at",
    "timestamp": "occurred_at",
    "eventtype": "event_type",
    "npsscore": "score",
    "duedate": "due_date",
    "paiddate": "paid_date",
    "openedat": "opened_at",
    "closedat": "closed_at",
}


def _normalize(name: str) -> str:
    return _NORMALIZE.sub("", name.strip().lower())


def suggest_mapping(source_columns: list[str], spec: EntitySpec) -> dict[str, str]:
    """Best-effort ``source -> field`` suggestions; unmatched columns are left
    out (for customers they become attributes; elsewhere they are ignored)."""
    canonical_by_norm = {_normalize(field): field for field in spec.field_names}
    used_fields: set[str] = set()
    suggestion: dict[str, str] = {}
    for column in source_columns:
        norm = _normalize(column)
        field = canonical_by_norm.get(norm) or _SYNONYMS.get(norm)
        if field is not None and field in spec.field_names and field not in used_fields:
            suggestion[column] = field
            used_fields.add(field)
    return suggestion


def validate_mapping(mapping: dict[str, str], spec: EntitySpec) -> None:
    """Raise ``ValidationError`` if the mapping is unusable."""
    valid_fields = set(spec.field_names)
    targeted: list[str] = []
    for source, field in mapping.items():
        if field not in valid_fields:
            raise ValidationError(f"Column {source!r} is mapped to unknown field {field!r}")
        targeted.append(field)

    duplicates = {field for field in targeted if targeted.count(field) > 1}
    if duplicates:
        raise ValidationError(
            f"These fields are mapped from more than one column: {', '.join(sorted(duplicates))}"
        )

    missing = [field for field in spec.required_fields if field not in targeted]
    if missing:
        raise ValidationError(f"Required fields are not mapped: {', '.join(missing)}")


def field_to_source(mapping: dict[str, str]) -> dict[str, str]:
    """Invert a validated ``source -> field`` mapping to ``field -> source``."""
    return {field: source for source, field in mapping.items()}
