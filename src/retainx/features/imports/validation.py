"""Row-level validation engine (FR-IMP-03).

Consumes a DataFrame plus a validated ``source -> field`` mapping and an
:class:`EntitySpec`, and returns a :class:`ValidationReport` containing the
typed valid records and a per-row error list. Pure and deterministic: no I/O,
no database, fully unit-testable.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

import pandas as pd

from retainx.domain.enums import ImportEntityType
from retainx.features.imports import coercion
from retainx.features.imports.mapping import field_to_source
from retainx.features.imports.records import build_record
from retainx.features.imports.spec import EntitySpec, FieldSpec, FieldType

# Header occupies spreadsheet row 1, so the first data row is row 2.
_FIRST_DATA_ROW = 2


@dataclass(frozen=True, slots=True)
class RowError:
    row_number: int
    field: str | None
    message: str


@dataclass(frozen=True, slots=True)
class ValidationReport:
    entity_type: ImportEntityType
    total_rows: int
    valid_records: tuple[Any, ...]
    row_errors: tuple[RowError, ...] = field(default_factory=tuple)

    @property
    def invalid_row_count(self) -> int:
        return len({error.row_number for error in self.row_errors})

    @property
    def valid_row_count(self) -> int:
        return len(self.valid_records)

    @property
    def is_fully_valid(self) -> bool:
        return not self.row_errors


def _coerce_field(spec: FieldSpec, raw: Any) -> Any:  # noqa: PLR0911  # one branch per FieldType
    match spec.field_type:
        case FieldType.STRING:
            return coercion.coerce_string(raw)
        case FieldType.DECIMAL:
            value = coercion.coerce_decimal(raw)
            _check_range(spec, value)
            return value
        case FieldType.INTEGER:
            value_int = coercion.coerce_int(raw)
            _check_range(spec, Decimal(value_int))
            return value_int
        case FieldType.DATE:
            return coercion.coerce_date(raw)
        case FieldType.DATETIME:
            return coercion.coerce_datetime(raw)
        case FieldType.BOOLEAN:
            return coercion.coerce_bool(raw)
        case FieldType.ENUM:
            assert spec.enum_values is not None
            return coercion.coerce_enum(raw, spec.enum_values)


def _check_range(spec: FieldSpec, value: Decimal) -> None:
    if spec.min_value is not None and value < Decimal(str(spec.min_value)):
        raise coercion.FieldCoercionError(f"must be >= {spec.min_value}")
    if spec.max_value is not None and value > Decimal(str(spec.max_value)):
        raise coercion.FieldCoercionError(f"must be <= {spec.max_value}")


def validate_frame(
    frame: pd.DataFrame, mapping: dict[str, str], spec: EntitySpec
) -> ValidationReport:
    """Validate every row, collecting typed records and row-level errors."""
    inverse = field_to_source(mapping)
    mapped_sources = set(mapping)
    extra_sources = [col for col in frame.columns if col not in mapped_sources]

    valid_records: list[Any] = []
    row_errors: list[RowError] = []
    seen_dedup: dict[str, int] = {}

    records = frame.to_dict(orient="records")
    for offset, raw_row in enumerate(records):
        row_number = _FIRST_DATA_ROW + offset
        values, errors = _validate_row(spec, inverse, raw_row, row_number)

        if spec.dedupe_field is not None and spec.dedupe_field in values:
            key = values[spec.dedupe_field]
            first_seen = seen_dedup.get(key)
            if first_seen is not None:
                errors.append(
                    RowError(
                        row_number,
                        spec.dedupe_field,
                        f"duplicate {spec.dedupe_field} {key!r} (first seen at row {first_seen})",
                    )
                )
            else:
                seen_dedup[key] = row_number

        if errors:
            row_errors.extend(errors)
            continue

        attributes = (
            {col: _attribute_value(raw_row[col]) for col in extra_sources}
            if spec.allow_extra_as_attributes
            else {}
        )
        valid_records.append(build_record(spec.entity_type, values, attributes))

    return ValidationReport(
        entity_type=spec.entity_type,
        total_rows=len(records),
        valid_records=tuple(valid_records),
        row_errors=tuple(row_errors),
    )


def _validate_row(
    spec: EntitySpec, inverse: dict[str, str], raw_row: dict[str, Any], row_number: int
) -> tuple[dict[str, Any], list[RowError]]:
    values: dict[str, Any] = {}
    errors: list[RowError] = []
    for field_spec in spec.fields:
        source = inverse.get(field_spec.name)
        raw = raw_row.get(source) if source is not None else None
        if coercion.is_missing(raw):
            if field_spec.required:
                errors.append(RowError(row_number, field_spec.name, "is required"))
            else:
                values[field_spec.name] = None
            continue
        try:
            values[field_spec.name] = _coerce_field(field_spec, raw)
        except coercion.FieldCoercionError as exc:
            errors.append(RowError(row_number, field_spec.name, str(exc)))
    return values, errors


def _attribute_value(raw: Any) -> Any:
    """JSON-safe representation of an unmapped extra column."""
    if coercion.is_missing(raw):
        return None
    return coercion.coerce_string(raw)
