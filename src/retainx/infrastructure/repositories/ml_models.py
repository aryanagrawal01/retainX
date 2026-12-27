"""Model registry repository (ml_models)."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from retainx.domain.entities import MlModel
from retainx.domain.enums import ModelStatus, ModelType
from retainx.infrastructure.repositories.base import OrgScopedRepository


class SqlMlModelRepository(OrgScopedRepository[MlModel]):
    def __init__(self, session: Session) -> None:
        super().__init__(session, MlModel)

    def add(self, model: MlModel) -> None:
        self._session.add(model)

    def get(self, org_id: UUID, model_id: UUID) -> MlModel | None:
        return self._session.execute(
            self._scoped(org_id).where(MlModel.id == model_id)
        ).scalar_one_or_none()

    def list_by_type(self, org_id: UUID, model_type: ModelType) -> list[MlModel]:
        rows = (
            self._session.execute(
                self._scoped(org_id)
                .where(MlModel.model_type == model_type)
                .order_by(MlModel.version.desc())
            )
            .scalars()
            .all()
        )
        return list(rows)

    def next_version(self, org_id: UUID, model_type: ModelType) -> int:
        current = self._session.execute(
            select(func.max(MlModel.version)).where(
                MlModel.org_id == org_id, MlModel.model_type == model_type
            )
        ).scalar_one_or_none()
        return (current or 0) + 1

    def get_production(self, org_id: UUID, model_type: ModelType) -> MlModel | None:
        return self._session.execute(
            self._scoped(org_id).where(
                MlModel.model_type == model_type,
                MlModel.status == ModelStatus.PRODUCTION,
            )
        ).scalar_one_or_none()

    def update_status(self, org_id: UUID, model_id: UUID, status: ModelStatus) -> None:
        model = self.get(org_id, model_id)
        if model is not None:
            model.status = status
            self._session.flush()
