"""In-memory fakes for the M7 churn/model-registry repositories."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from uuid import UUID

from retainx.domain.entities import ChurnPrediction, MlModel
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


class InMemoryChurnPredictionRepository:
    def __init__(self) -> None:
        self.rows: list[ChurnPrediction] = []

    def add(self, prediction: ChurnPrediction) -> None:
        self.rows.append(prediction)

    def _for_customer(self, org_id: UUID, customer_id: UUID) -> list[ChurnPrediction]:
        matches = [p for p in self.rows if p.org_id == org_id and p.customer_id == customer_id]
        matches.sort(key=lambda p: (p.predicted_at, str(p.id)), reverse=True)
        return matches

    def latest_for_customer(self, org_id: UUID, customer_id: UUID) -> ChurnPrediction | None:
        matches = self._for_customer(org_id, customer_id)
        return matches[0] if matches else None

    def history_for_customer(
        self, org_id: UUID, customer_id: UUID, limit: int
    ) -> list[ChurnPrediction]:
        return self._for_customer(org_id, customer_id)[:limit]

    def latest_per_customer(self, org_id: UUID) -> list[ChurnPrediction]:
        latest: dict[UUID, ChurnPrediction] = {}
        for prediction in self.rows:
            if prediction.org_id != org_id:
                continue
            current = latest.get(prediction.customer_id)
            if current is None or prediction.predicted_at >= current.predicted_at:
                latest[prediction.customer_id] = prediction
        return list(latest.values())

    def latest_predicted_at(self, org_id: UUID) -> datetime | None:
        moments = [p.predicted_at for p in self.rows if p.org_id == org_id]
        return max(moments) if moments else None

    def band_distribution(self, org_id: UUID) -> Mapping[str, int]:
        counts: dict[str, int] = {}
        for prediction in self.latest_per_customer(org_id):
            key = prediction.risk_band.value
            counts[key] = counts.get(key, 0) + 1
        return counts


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
