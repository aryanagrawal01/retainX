"""In-memory fakes for the M7 churn/model-registry repositories."""

from __future__ import annotations

from uuid import UUID

from retainx.domain.entities import MlModel
from retainx.domain.enums import ModelStatus, ModelType
from retainx.domain.read_models import TrainingSnapshotRow
from tests.fakes_features import InMemoryFeatureSnapshotRepository
from tests.fakes_imports import InMemoryCustomerRepository


class InMemoryMlModelRepository:
    def __init__(self) -> None:
        self.rows: list[MlModel] = []

    def add(self, model: MlModel) -> None:
        self.rows.append(model)

    def _for_org(self, org_id: UUID) -> list[MlModel]:
        return [m for m in self.rows if m.org_id == org_id]

    def get(self, org_id: UUID, model_id: UUID) -> MlModel | None:
        return next((m for m in self._for_org(org_id) if m.id == model_id), None)

    def list_by_type(self, org_id: UUID, model_type: ModelType) -> list[MlModel]:
        models = [m for m in self._for_org(org_id) if m.model_type is model_type]
        models.sort(key=lambda m: m.version, reverse=True)
        return models

    def next_version(self, org_id: UUID, model_type: ModelType) -> int:
        versions = [m.version for m in self._for_org(org_id) if m.model_type is model_type]
        return (max(versions) if versions else 0) + 1

    def get_production(self, org_id: UUID, model_type: ModelType) -> MlModel | None:
        return next(
            (
                m
                for m in self._for_org(org_id)
                if m.model_type is model_type and m.status is ModelStatus.PRODUCTION
            ),
            None,
        )

    def update_status(self, org_id: UUID, model_id: UUID, status: ModelStatus) -> None:
        model = self.get(org_id, model_id)
        if model is not None:
            model.status = status


class InMemoryTrainingDataRepository:
    """Assembles training rows from the snapshot and customer fakes, mirroring
    the SQL repository's JOIN of feature snapshots with churn outcomes."""

    def __init__(
        self,
        snapshots: InMemoryFeatureSnapshotRepository,
        customers: InMemoryCustomerRepository,
    ) -> None:
        self._snapshots = snapshots
        self._customers = customers

    def load_training_rows(
        self, org_id: UUID, feature_set_version: str
    ) -> list[TrainingSnapshotRow]:
        rows: list[TrainingSnapshotRow] = []
        for snapshot in self._snapshots.rows:
            if snapshot.org_id != org_id or snapshot.feature_set_version != feature_set_version:
                continue
            customer = self._customers.get(org_id, snapshot.customer_id)
            if customer is None:
                continue
            rows.append(
                TrainingSnapshotRow(
                    snapshot_id=snapshot.id,
                    customer_id=snapshot.customer_id,
                    feature_set_version=snapshot.feature_set_version,
                    computed_at=snapshot.computed_at,
                    features=dict(snapshot.features),
                    customer_status=customer.status,
                    churned_at=customer.churned_at,
                )
            )
        rows.sort(key=lambda r: (r.computed_at, str(r.snapshot_id)))
        return rows
