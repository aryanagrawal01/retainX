"""Import pipeline DTOs."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from retainx.domain.entities import ImportJob
from retainx.domain.enums import ImportEntityType, ImportJobStatus
from retainx.features.imports.spec import EntitySpec
from retainx.features.imports.validation import ValidationReport

# Cap on inline errors returned to the UI; the full set is in the CSV report.
MAX_INLINE_ERRORS = 200


class CanonicalFieldDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    label: str
    required: bool
    field_type: str
    enum_values: tuple[str, ...] | None


class ImportPreviewDTO(BaseModel):
    """Source columns + a suggested mapping, for the column-mapping UI."""

    model_config = ConfigDict(frozen=True)

    entity_type: ImportEntityType
    source_columns: tuple[str, ...]
    suggested_mapping: dict[str, str]
    canonical_fields: tuple[CanonicalFieldDTO, ...]

    @classmethod
    def build(
        cls,
        spec: EntitySpec,
        source_columns: list[str],
        suggested_mapping: dict[str, str],
    ) -> ImportPreviewDTO:
        return cls(
            entity_type=spec.entity_type,
            source_columns=tuple(source_columns),
            suggested_mapping=suggested_mapping,
            canonical_fields=tuple(
                CanonicalFieldDTO(
                    name=f.name,
                    label=f.label,
                    required=f.required,
                    field_type=f.field_type.value,
                    enum_values=f.enum_values,
                )
                for f in spec.fields
            ),
        )


class RowErrorDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    row_number: int
    field: str | None
    message: str


class ImportJobDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    entity_type: ImportEntityType
    file_name: str
    status: ImportJobStatus
    total_rows: int | None
    valid_rows: int | None
    invalid_rows: int | None
    message: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    has_error_report: bool

    @classmethod
    def from_entity(cls, job: ImportJob) -> ImportJobDTO:
        return cls(
            id=job.id,
            entity_type=job.entity_type,
            file_name=job.file_name,
            status=job.status,
            total_rows=job.total_rows,
            valid_rows=job.valid_rows,
            invalid_rows=job.invalid_rows,
            message=job.message,
            created_at=job.created_at,
            started_at=job.started_at,
            finished_at=job.finished_at,
            has_error_report=job.error_report_path is not None,
        )


class ValidationReportDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    job_id: UUID
    entity_type: ImportEntityType
    status: ImportJobStatus
    total_rows: int
    valid_rows: int
    invalid_rows: int
    will_fail: bool
    message: str | None
    errors: tuple[RowErrorDTO, ...]
    truncated_errors: bool

    @classmethod
    def build(
        cls,
        job_id: UUID,
        report: ValidationReport,
        status: ImportJobStatus,
        will_fail: bool,
        message: str | None,
    ) -> ValidationReportDTO:
        errors = report.row_errors[:MAX_INLINE_ERRORS]
        return cls(
            job_id=job_id,
            entity_type=report.entity_type,
            status=status,
            total_rows=report.total_rows,
            valid_rows=report.valid_row_count,
            invalid_rows=report.invalid_row_count,
            will_fail=will_fail,
            message=message,
            errors=tuple(
                RowErrorDTO(row_number=e.row_number, field=e.field, message=e.message)
                for e in errors
            ),
            truncated_errors=len(report.row_errors) > MAX_INLINE_ERRORS,
        )


class DataProfileDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    job_id: UUID
    profile: dict[str, Any]
