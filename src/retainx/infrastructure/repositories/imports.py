"""Import job and data profile repositories."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from retainx.core.pagination import Page, PageRequest
from retainx.domain.entities import DataProfile, ImportJob
from retainx.domain.enums import ImportJobStatus
from retainx.infrastructure.repositories.base import OrgScopedRepository


class SqlImportJobRepository(OrgScopedRepository[ImportJob]):
    def __init__(self, session: Session) -> None:
        super().__init__(session, ImportJob)

    def add(self, job: ImportJob) -> None:
        self._session.add(job)

    def get(self, org_id: UUID, job_id: UUID) -> ImportJob | None:
        return self._session.execute(
            self._scoped(org_id).where(ImportJob.id == job_id)
        ).scalar_one_or_none()

    def list_page(self, org_id: UUID, page: PageRequest) -> Page[ImportJob]:
        stmt = self._scoped(org_id).order_by(ImportJob.created_at.desc(), ImportJob.id.desc())
        return self._paginate(stmt, page)


class SqlDataProfileRepository(OrgScopedRepository[DataProfile]):
    def __init__(self, session: Session) -> None:
        super().__init__(session, DataProfile)

    def add(self, profile: DataProfile) -> None:
        self._session.add(profile)

    def get_for_job(self, org_id: UUID, import_job_id: UUID) -> DataProfile | None:
        return self._session.execute(
            self._scoped(org_id).where(DataProfile.import_job_id == import_job_id)
        ).scalar_one_or_none()

    def latest_for_entity(self, org_id: UUID, entity_type: str) -> DataProfile | None:
        """Most recent profile whose job targeted ``entity_type`` and finished
        successfully — the drift baseline for the next import of that entity."""
        stmt = (
            self._scoped(org_id)
            .join(ImportJob, DataProfile.import_job_id == ImportJob.id)
            .where(
                ImportJob.entity_type == entity_type,
                ImportJob.status.in_(
                    (ImportJobStatus.COMPLETED, ImportJobStatus.PARTIALLY_COMPLETED)
                ),
            )
            .order_by(DataProfile.created_at.desc())
            .limit(1)
        )
        return self._session.execute(stmt).scalars().first()
