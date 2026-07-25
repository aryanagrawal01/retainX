"""ImportService: upload, validate, profile, and execute imports (FR-IMP).

Lifecycle (FR-IMP-04)::

    create_import_job  -> PENDING
    validate_job       -> VALIDATING  (or FAILED if unusable)
    execute_job        -> IMPORTING -> COMPLETED | PARTIALLY_COMPLETED | FAILED

An execution runs in a single transaction so a failure never leaves customer
data half-written; if it raises, the job is marked FAILED in a fresh
transaction so the job record always tells the truth (section 13.4).
"""

from __future__ import annotations

import csv
import hashlib
import io
from collections.abc import Callable, Sequence
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from retainx.config.settings import Settings
from retainx.core.auth_context import AuthContext
from retainx.core.authz import AccessGuard, Permission
from retainx.core.exceptions import (
    NotFoundError,
    UnsupportedFileError,
    ValidationError,
    ValidationThresholdExceededError,
)
from retainx.core.pagination import Page, PageRequest
from retainx.core.time import Clock
from retainx.domain.entities import DataProfile, ImportJob
from retainx.domain.enums import ImportEntityType, ImportJobStatus, NotificationType
from retainx.domain.interfaces.gateways import FileStore
from retainx.domain.interfaces.repositories import (
    CustomerRepository,
    DataProfileRepository,
    EventRepository,
    ImportJobRepository,
    MetricEventRepository,
    NotificationRepository,
)
from retainx.domain.interfaces.uow import UnitOfWork, UnitOfWorkFactory
from retainx.domain.read_models import InsertResult, UpsertResult
from retainx.features.audit.actions import AuditAction
from retainx.features.audit.service import AuditWriter
from retainx.features.imports.lifecycle import IMPORT_JOB_MACHINE
from retainx.features.imports.mapping import suggest_mapping, validate_mapping
from retainx.features.imports.reader import ALLOWED_EXTENSIONS, read_tabular, source_columns
from retainx.features.imports.schemas import (
    DataProfileDTO,
    ImportJobDTO,
    ImportPreviewDTO,
    ValidationReportDTO,
)
from retainx.features.imports.spec import spec_for
from retainx.features.imports.validation import ValidationReport, validate_frame
from retainx.features.metrics.names import MetricName
from retainx.features.metrics.service import MetricsWriter
from retainx.features.notifications.service import NotificationWriter
from retainx.features.profiling.profiler import profile_frame

# A file with more than this share of invalid rows is rejected outright
# (UC-03 alt: "> threshold invalid rows -> failed, nothing persisted").
MAX_INVALID_RATIO = 0.5

CustomerRepoFactory = Callable[[Session], CustomerRepository]
EventRepoFactory = Callable[[Session], EventRepository]
JobRepoFactory = Callable[[Session], ImportJobRepository]
ProfileRepoFactory = Callable[[Session], DataProfileRepository]
NotificationRepoFactory = Callable[[Session], NotificationRepository]
MetricEventRepoFactory = Callable[[Session], MetricEventRepository]


class ImportService:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        jobs: JobRepoFactory,
        profiles: ProfileRepoFactory,
        customers: CustomerRepoFactory,
        events: EventRepoFactory,
        file_store: FileStore,
        notifications: NotificationRepoFactory,
        notifier: NotificationWriter,
        metric_events: MetricEventRepoFactory,
        metrics: MetricsWriter,
        audit: AuditWriter,
        guard: AccessGuard,
        settings: Settings,
        clock: Clock,
    ) -> None:
        self._uow_factory = uow_factory
        self._jobs = jobs
        self._profiles = profiles
        self._customers = customers
        self._events = events
        self._files = file_store
        self._notifications = notifications
        self._notifier = notifier
        self._metric_events = metric_events
        self._metrics = metrics
        self._audit = audit
        self._guard = guard
        self._settings = settings
        self._clock = clock

    # --- Preview (no persistence) -------------------------------------------

    def preview(
        self, ctx: AuthContext, entity_type: ImportEntityType, filename: str, content: bytes
    ) -> ImportPreviewDTO:
        """Read the file's columns and suggest a mapping for the mapping UI."""
        self._guard.require(ctx, Permission.DATA_IMPORT)
        self._check_file(filename, content)
        spec = spec_for(entity_type)
        columns = source_columns(filename, content)
        return ImportPreviewDTO.build(spec, columns, suggest_mapping(columns, spec))

    # --- Create --------------------------------------------------------------

    def create_import_job(
        self,
        ctx: AuthContext,
        entity_type: ImportEntityType,
        filename: str,
        content: bytes,
        mapping: dict[str, str],
    ) -> ImportJobDTO:
        self._guard.require(ctx, Permission.DATA_IMPORT)
        self._check_file(filename, content)
        spec = spec_for(entity_type)
        validate_mapping(mapping, spec)
        # Fail fast if the file cannot be parsed at all.
        read_tabular(filename, content)

        stored_path = self._files.save_upload(ctx.org_id, filename, content)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            job = ImportJob(
                id=uuid4(),
                org_id=ctx.org_id,
                created_by=ctx.user_id,
                entity_type=entity_type,
                file_name=filename,
                file_hash=hashlib.sha256(content).hexdigest(),
                stored_path=stored_path,
                status=ImportJobStatus.PENDING,
                column_mapping=dict(mapping),
            )
            self._jobs(uow.session).add(job)
            self._audit.record_in(
                uow.session,
                org_id=ctx.org_id,
                actor_id=ctx.user_id,
                action=AuditAction.IMPORT_CREATED,
                entity_type="import_job",
                entity_id=job.id,
                detail={"entity": entity_type.value, "file": filename},
            )
            uow.commit()
            return ImportJobDTO.from_entity(job)

    # --- Validate ------------------------------------------------------------

    def validate_job(self, ctx: AuthContext, job_id: UUID) -> ValidationReportDTO:
        """Validate the stored file, build the data profile, and persist counts.

        A job with no data rows, no valid rows, or an invalid-row share above
        ``MAX_INVALID_RATIO`` is transitioned to FAILED; otherwise it rests in
        VALIDATING awaiting :meth:`execute_job`.
        """
        self._guard.require(ctx, Permission.DATA_IMPORT)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            job = self._require_job(uow.session, ctx.org_id, job_id)
            if job.status is not ImportJobStatus.PENDING:
                raise ValidationError(f"Job cannot be validated from status {job.status.value!r}")
            IMPORT_JOB_MACHINE.validate(job.status, ImportJobStatus.VALIDATING)
            job.status = ImportJobStatus.VALIDATING
            job.started_at = self._clock.now()

            report = self._run_validation(job)
            self._store_profile(uow, ctx.org_id, job)

            job.total_rows = report.total_rows
            job.valid_rows = report.valid_row_count
            job.invalid_rows = report.invalid_row_count
            self._store_error_report(ctx.org_id, job, report)

            will_fail, message = self._validation_verdict(report)
            if will_fail:
                IMPORT_JOB_MACHINE.validate(job.status, ImportJobStatus.FAILED)
                job.status = ImportJobStatus.FAILED
                job.finished_at = self._clock.now()
                job.message = message
                self._audit.record_in(
                    uow.session,
                    org_id=ctx.org_id,
                    actor_id=ctx.user_id,
                    action=AuditAction.IMPORT_FAILED,
                    entity_type="import_job",
                    entity_id=job.id,
                    detail={"reason": message},
                )
            else:
                self._audit.record_in(
                    uow.session,
                    org_id=ctx.org_id,
                    actor_id=ctx.user_id,
                    action=AuditAction.IMPORT_VALIDATED,
                    entity_type="import_job",
                    entity_id=job.id,
                    detail={"valid": report.valid_row_count, "invalid": report.invalid_row_count},
                )

            dto = ValidationReportDTO.build(
                job_id=job.id,
                report=report,
                status=job.status,
                will_fail=will_fail,
                message=message,
            )
            uow.commit()
            return dto

    # --- Execute -------------------------------------------------------------

    def execute_job(self, ctx: AuthContext, job_id: UUID) -> ImportJobDTO:
        self._guard.require(ctx, Permission.DATA_IMPORT)
        try:
            return self._execute_within_transaction(ctx, job_id)
        except (UnsupportedFileError, ValidationThresholdExceededError) as exc:
            self._mark_failed(ctx, job_id, str(exc))
            raise

    def _execute_within_transaction(self, ctx: AuthContext, job_id: UUID) -> ImportJobDTO:
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            job = self._require_job(uow.session, ctx.org_id, job_id)
            if job.status is not ImportJobStatus.VALIDATING:
                raise ValidationError(f"Job cannot be executed from status {job.status.value!r}")
            IMPORT_JOB_MACHINE.validate(job.status, ImportJobStatus.IMPORTING)
            job.status = ImportJobStatus.IMPORTING

            report = self._run_validation(job)
            if report.total_rows == 0 or report.valid_row_count == 0:
                raise ValidationThresholdExceededError(
                    invalid_rows=report.invalid_row_count, total_rows=report.total_rows
                )

            persisted, unmatched = self._persist(uow.session, ctx.org_id, job.entity_type, report)

            final_status, message = self._final_status(report, persisted, unmatched)
            IMPORT_JOB_MACHINE.validate(job.status, final_status)
            job.status = final_status
            job.finished_at = self._clock.now()
            job.message = message
            self._audit.record_in(
                uow.session,
                org_id=ctx.org_id,
                actor_id=ctx.user_id,
                action=(
                    AuditAction.IMPORT_COMPLETED
                    if final_status is ImportJobStatus.COMPLETED
                    else AuditAction.IMPORT_PARTIALLY_COMPLETED
                ),
                entity_type="import_job",
                entity_id=job.id,
                detail={"persisted": persisted, "unmatched": unmatched},
            )
            self._notifier.emit_in(
                uow.session,
                self._notifications,
                org_id=ctx.org_id,
                user_id=job.created_by,
                notif_type=NotificationType.IMPORT_COMPLETED,
                title=f"Import '{job.file_name}' {final_status.value}",
                body=f"{persisted} row(s) persisted, {unmatched} unmatched.",
                link_entity_type="import_job",
                link_entity_id=job.id,
            )
            self._metrics.record_in(
                uow.session,
                self._metric_events,
                org_id=ctx.org_id,
                metric=MetricName.IMPORT_COMPLETED,
                now=self._clock.now(),
            )
            dto = ImportJobDTO.from_entity(job)
            uow.commit()
            return dto

    # --- Reads ---------------------------------------------------------------

    def get_job(self, ctx: AuthContext, job_id: UUID) -> ImportJobDTO:
        self._guard.require(ctx, Permission.DATA_IMPORT)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            return ImportJobDTO.from_entity(self._require_job(uow.session, ctx.org_id, job_id))

    def list_jobs(self, ctx: AuthContext, page: PageRequest) -> Page[ImportJobDTO]:
        self._guard.require(ctx, Permission.DATA_IMPORT)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            result = self._jobs(uow.session).list_page(ctx.org_id, page)
            return Page(
                items=tuple(ImportJobDTO.from_entity(job) for job in result.items),
                total=result.total,
                page=result.page,
                page_size=result.page_size,
            )

    def get_profile(self, ctx: AuthContext, job_id: UUID) -> DataProfileDTO:
        self._guard.require(ctx, Permission.DATA_IMPORT)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            self._require_job(uow.session, ctx.org_id, job_id)
            profile = self._profiles(uow.session).get_for_job(ctx.org_id, job_id)
            if profile is None:
                raise NotFoundError("DataProfile", str(job_id))
            return DataProfileDTO(job_id=job_id, profile=dict(profile.profile))

    def download_error_report(self, ctx: AuthContext, job_id: UUID) -> bytes:
        self._guard.require(ctx, Permission.DATA_IMPORT)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            job = self._require_job(uow.session, ctx.org_id, job_id)
            if job.error_report_path is None:
                raise NotFoundError("ErrorReport", str(job_id))
            return self._files.read(ctx.org_id, job.error_report_path)

    # --- Internals -----------------------------------------------------------

    def _run_validation(self, job: ImportJob) -> ValidationReport:
        content = self._files.read(job.org_id, job.stored_path)
        frame = read_tabular(job.file_name, content)
        spec = spec_for(job.entity_type)
        return validate_frame(frame, dict(job.column_mapping), spec)

    def _store_profile(self, uow: UnitOfWork, org_id: UUID, job: ImportJob) -> None:
        content = self._files.read(org_id, job.stored_path)
        frame = read_tabular(job.file_name, content)
        baseline = self._profiles(uow.session).latest_for_entity(org_id, job.entity_type.value)
        report = profile_frame(frame, baseline.profile if baseline else None)
        self._profiles(uow.session).add(
            DataProfile(
                id=uuid4(),
                org_id=org_id,
                import_job_id=job.id,
                profile=report.to_dict(),
            )
        )

    def _store_error_report(self, org_id: UUID, job: ImportJob, report: ValidationReport) -> None:
        if not report.row_errors:
            return
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(("row_number", "field", "message"))
        for error in report.row_errors:
            writer.writerow((error.row_number, error.field or "", error.message))
        job.error_report_path = self._files.save_text(
            org_id, "error_reports", f"errors_{job.id}.csv", buffer.getvalue()
        )

    def _validation_verdict(self, report: ValidationReport) -> tuple[bool, str | None]:
        if report.total_rows == 0:
            return True, "The file has no data rows."
        if report.valid_row_count == 0:
            return True, "No rows passed validation."
        ratio = report.invalid_row_count / report.total_rows
        if ratio > MAX_INVALID_RATIO:
            return (
                True,
                f"{report.invalid_row_count} of {report.total_rows} rows are invalid "
                f"(over the {round(MAX_INVALID_RATIO * 100)}% threshold).",
            )
        return False, None

    def _persist(
        self,
        session: Session,
        org_id: UUID,
        entity_type: ImportEntityType,
        report: ValidationReport,
    ) -> tuple[int, int]:
        """Persist valid records; return (persisted_count, unmatched_count)."""
        records = report.valid_records
        if entity_type is ImportEntityType.CUSTOMERS:
            result: UpsertResult = self._customers(session).upsert_batch(org_id, records)
            return result.total, 0

        external_ids = [r.external_customer_id for r in records]
        id_map = self._customers(session).id_map_for_external_ids(org_id, external_ids)
        insert = self._insert_events(session, org_id, entity_type, id_map, records)
        return insert.inserted, len(insert.unmatched_external_ids)

    def _insert_events(
        self,
        session: Session,
        org_id: UUID,
        entity_type: ImportEntityType,
        id_map: Any,
        records: Sequence[Any],
    ) -> InsertResult:
        events = self._events(session)
        match entity_type:
            case ImportEntityType.TRANSACTIONS:
                return events.insert_transactions(org_id, id_map, records)
            case ImportEntityType.USAGE:
                return events.insert_usage_events(org_id, id_map, records)
            case ImportEntityType.TICKETS:
                return events.insert_support_tickets(org_id, id_map, records)
            case ImportEntityType.PAYMENTS:
                return events.insert_payments(org_id, id_map, records)
            case ImportEntityType.NPS:
                return events.insert_nps_responses(org_id, id_map, records)
            case _:  # pragma: no cover - customers handled before this call
                raise ValidationError(f"Unsupported entity type {entity_type.value!r}")

    def _final_status(
        self, report: ValidationReport, persisted: int, unmatched: int
    ) -> tuple[ImportJobStatus, str | None]:
        if report.invalid_row_count == 0 and unmatched == 0:
            return ImportJobStatus.COMPLETED, f"Imported {persisted} record(s)."
        parts = [f"Imported {persisted} record(s)"]
        if report.invalid_row_count:
            parts.append(f"{report.invalid_row_count} row(s) failed validation")
        if unmatched:
            parts.append(f"{unmatched} row(s) referenced unknown customers")
        return ImportJobStatus.PARTIALLY_COMPLETED, "; ".join(parts) + "."

    def _mark_failed(self, ctx: AuthContext, job_id: UUID, message: str) -> None:
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            job = self._jobs(uow.session).get(ctx.org_id, job_id)
            if job is None or job.status in _TERMINAL:
                return
            IMPORT_JOB_MACHINE.validate(job.status, ImportJobStatus.FAILED)
            job.status = ImportJobStatus.FAILED
            job.finished_at = self._clock.now()
            job.message = message
            self._audit.record_in(
                uow.session,
                org_id=ctx.org_id,
                actor_id=ctx.user_id,
                action=AuditAction.IMPORT_FAILED,
                entity_type="import_job",
                entity_id=job.id,
                detail={"reason": message},
            )
            self._notifier.emit_in(
                uow.session,
                self._notifications,
                org_id=ctx.org_id,
                user_id=job.created_by,
                notif_type=NotificationType.IMPORT_FAILED,
                title=f"Import '{job.file_name}' failed",
                body=message,
                link_entity_type="import_job",
                link_entity_id=job.id,
            )
            self._metrics.record_in(
                uow.session,
                self._metric_events,
                org_id=ctx.org_id,
                metric=MetricName.IMPORT_FAILED,
                now=self._clock.now(),
            )
            uow.commit()

    def _require_job(self, session: Session, org_id: UUID, job_id: UUID) -> ImportJob:
        job = self._jobs(session).get(org_id, job_id)
        if job is None:
            raise NotFoundError("ImportJob", str(job_id))
        return job

    def _check_file(self, filename: str, content: bytes) -> None:
        if not filename.lower().endswith(ALLOWED_EXTENSIONS):
            raise UnsupportedFileError(
                f"Unsupported file type; allowed: {', '.join(ALLOWED_EXTENSIONS)}"
            )
        max_bytes = self._settings.upload_max_mb * 1024 * 1024
        if len(content) > max_bytes:
            raise UnsupportedFileError(
                f"File exceeds the {self._settings.upload_max_mb} MB upload limit"
            )
        if len(content) == 0:
            raise UnsupportedFileError("File is empty")


_TERMINAL = frozenset(
    {
        ImportJobStatus.COMPLETED,
        ImportJobStatus.PARTIALLY_COMPLETED,
        ImportJobStatus.FAILED,
    }
)
