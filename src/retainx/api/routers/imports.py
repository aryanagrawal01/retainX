"""Data import: preview → map columns → validate → commit.

The upload itself is multipart because the file is the payload. Everything
after that is JSON against a job id, mirroring the service's own lifecycle
(pending → validating → importing → completed / partially_completed / failed).
"""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, File, Form, Query, UploadFile
from fastapi.responses import Response

from retainx.api.deps import CurrentContext, Facade
from retainx.api.serialization import camelize, camelize_dict
from retainx.core.pagination import PageRequest
from retainx.domain.enums import ImportEntityType

router = APIRouter(prefix="/imports", tags=["imports"])

# Extensions the reader accepts (features/imports/reader.py).
ACCEPTED_EXTENSIONS = [".csv", ".xlsx", ".xls"]


@router.get("/entity-types")
def entity_types() -> dict[str, Any]:
    """The six streams RetainX ingests, in the order they should be loaded.

    Customers must come first: every event row is matched to a customer by its
    external id, so events imported before their customers cannot be linked.
    """
    order = [
        ("customers", "Customers", "The account list itself — import this first."),
        ("transactions", "Transactions", "Purchases and renewals, for recency and monetary value."),
        ("usage", "Usage events", "Product activity, the strongest churn signal."),
        ("tickets", "Support tickets", "Volume, severity and sentiment of support contact."),
        ("payments", "Payments", "Invoice timing, for late and failed payment signals."),
        ("nps", "NPS responses", "Survey scores and their trend."),
    ]
    return {
        "acceptedExtensions": ACCEPTED_EXTENSIONS,
        "entityTypes": [{"value": v, "label": label, "description": d} for v, label, d in order],
    }


@router.post("/preview")
async def preview(
    ctx: CurrentContext,
    facade: Facade,
    entityType: Annotated[str, Form()],
    file: Annotated[UploadFile, File()],
) -> dict[str, Any]:
    """Read the file's headers and propose a column mapping.

    Nothing is written: this only inspects the upload so the user can confirm
    or correct how their columns line up with RetainX's canonical fields.
    """
    content = await file.read()
    result = facade.preview_import(
        ctx, ImportEntityType(entityType), file.filename or "upload.csv", content
    )
    return {
        "entityType": result.entity_type.value,
        "fileName": file.filename,
        "sizeBytes": len(content),
        "sourceColumns": list(result.source_columns),
        "suggestedMapping": dict(result.suggested_mapping),
        "canonicalFields": [
            {
                "name": f.name,
                "label": f.label,
                "required": f.required,
                "fieldType": f.field_type,
                "enumValues": list(f.enum_values) if f.enum_values else None,
            }
            for f in result.canonical_fields
        ],
    }


@router.post("/jobs")
async def create_job(
    ctx: CurrentContext,
    facade: Facade,
    entityType: Annotated[str, Form()],
    mapping: Annotated[str, Form()],
    file: Annotated[UploadFile, File()],
) -> dict[str, Any]:
    """Create the job with the confirmed mapping. `mapping` is a JSON object."""
    import json

    content = await file.read()
    job = facade.create_import_job(
        ctx,
        ImportEntityType(entityType),
        file.filename or "upload.csv",
        content,
        json.loads(mapping),
    )
    return camelize_dict(job)


@router.post("/jobs/{job_id}/validate")
def validate(job_id: UUID, ctx: CurrentContext, facade: Facade) -> dict[str, Any]:
    """Row-by-row validation. Reports what would fail before anything is written."""
    report = facade.validate_import_job(ctx, job_id)
    return {
        "jobId": str(report.job_id),
        "entityType": report.entity_type.value,
        "status": report.status.value,
        "totalRows": report.total_rows,
        "validRows": report.valid_rows,
        "invalidRows": report.invalid_rows,
        "willFail": report.will_fail,
        "message": report.message,
        "truncatedErrors": report.truncated_errors,
        "errors": [
            {"rowNumber": e.row_number, "field": e.field, "message": e.message}
            for e in report.errors
        ],
    }


@router.post("/jobs/{job_id}/execute")
def execute(job_id: UUID, ctx: CurrentContext, facade: Facade) -> dict[str, Any]:
    """Commit the valid rows. Invalid rows are reported, never silently dropped."""
    return camelize_dict(facade.execute_import_job(ctx, job_id))


@router.get("/jobs")
def list_jobs(
    ctx: CurrentContext,
    facade: Facade,
    page: int = 1,
    pageSize: int = Query(default=25, le=200),
) -> dict[str, Any]:
    result = facade.list_import_jobs(ctx, PageRequest(page=page, page_size=pageSize))
    return {
        "items": [camelize(job) for job in result.items],
        "total": result.total,
        "page": result.page,
        "pageSize": result.page_size,
    }


@router.get("/jobs/{job_id}")
def get_job(job_id: UUID, ctx: CurrentContext, facade: Facade) -> dict[str, Any]:
    return camelize_dict(facade.get_import_job(ctx, job_id))


@router.get("/jobs/{job_id}/errors")
def error_report(job_id: UUID, ctx: CurrentContext, facade: Facade) -> Response:
    """The rejected rows as CSV, so they can be corrected and re-uploaded."""
    csv_bytes = facade.download_error_report(ctx, job_id)
    return Response(
        content=csv_bytes,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="import-errors-{job_id}.csv"'},
    )
