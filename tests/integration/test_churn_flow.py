"""End-to-end churn training against real PostgreSQL (M7 exit criteria).

Seeds as-of feature snapshots with churn outcomes, trains through the real
service (SQL repos + file-store artifact + audit), then promotes across
versions and asserts the exactly-one-production guarantee at the database level.
Uses a lowered minimum sample size so the run stays fast; the production default
(and its InsufficientDataError) is checked separately through the facade.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from retainx.app.container import Container
from retainx.app.facade import AppFacade
from retainx.core.auth_context import AuthContext
from retainx.core.exceptions import InsufficientDataError
from retainx.core.pagination import PageRequest
from retainx.domain.entities import FeatureSnapshot
from retainx.domain.enums import CustomerStatus, ModelStatus, ModelType
from retainx.domain.read_models import CustomerUpsert
from retainx.features.auth.schemas import RegisterOrgRequest
from retainx.features.churn.schemas import TrainRequest
from retainx.features.churn.service import ChurnService
from retainx.infrastructure.repositories import (
    SqlCustomerRepository,
    SqlFeatureSnapshotRepository,
    SqlMlModelRepository,
    SqlNotificationRepository,
    SqlTrainingDataRepository,
    SqlUserRepository,
)
from retainx.ml.registry import deserialize_model
from tests.factories import KNOWN_PASSWORD, unique_email, unique_org_name

pytestmark = pytest.mark.integration


@pytest.fixture()
def ctx(app_facade: AppFacade) -> AuthContext:
    result = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("churn"),
            password=KNOWN_PASSWORD,
            full_name="Churn Admin",
        )
    )
    return app_facade.verify_session(result.token)


def _service(container: Container) -> ChurnService:
    return ChurnService(
        uow_factory=container.unit_of_work,
        training_data=SqlTrainingDataRepository,
        models=SqlMlModelRepository,
        file_store=container.file_store,
        users=SqlUserRepository,
        notifications=SqlNotificationRepository,
        notifier=container.notification_writer,
        audit=container.audit_writer,
        guard=container.guard,
        clock=container.clock,
        min_rows=40,
        min_positives=8,
    )


def _seed_labeled(container: Container, org_id: UUID, total: int = 60) -> None:
    now = datetime.now(UTC)
    cutoff = now - timedelta(days=200)
    churn_date = (now - timedelta(days=170)).date()
    with container.unit_of_work() as uow:
        uow.bind_org(org_id)
        customers = SqlCustomerRepository(uow.session)
        externals = [f"C{i}" for i in range(total)]
        customers.upsert_batch(
            org_id,
            [
                CustomerUpsert(
                    external_customer_id=ext,
                    name=ext,
                    mrr=Decimal("100"),
                    status=CustomerStatus.CHURNED if (i % 3 == 0) else CustomerStatus.ACTIVE,
                    churned_at=churn_date if (i % 3 == 0) else None,
                )
                for i, ext in enumerate(externals)
            ],
        )
        uow.session.flush()
        id_map = customers.id_map_for_external_ids(org_id, externals)
        snapshots = SqlFeatureSnapshotRepository(uow.session)
        for i, ext in enumerate(externals):
            positive = i % 3 == 0
            snapshots.add(
                FeatureSnapshot(
                    id=uuid4(),
                    org_id=org_id,
                    customer_id=id_map[ext],
                    feature_set_version="fs_v1",
                    computed_at=cutoff + timedelta(hours=i),
                    features={
                        "recency_days": (300.0 if positive else 10.0) + i * 0.01,
                        "usage_events_30d": 1.0 if positive else 40.0,
                        "frequency_365d": 1.0 if positive else 12.0,
                    },
                )
            )
        uow.commit()


def test_train_registers_and_persists_artifact(
    app_container: Container, app_facade: AppFacade, ctx: AuthContext
) -> None:
    _seed_labeled(app_container, ctx.org_id)
    service = _service(app_container)

    model = service.train_model(ctx, TrainRequest())
    assert model.version == 1
    assert model.status is ModelStatus.STAGING
    assert model.training_rows == 60
    assert model.feature_set_version == "fs_v1"
    assert len(model.training_data_hash) == 64

    # The artifact is stored and reloads into a working model.
    artifact_path = _artifact_path(app_container, ctx.org_id, model.id)
    reloaded = deserialize_model(app_container.file_store.read(ctx.org_id, artifact_path))
    assert reloaded.feature_set_version == "fs_v1"

    # Training is audited.
    actions = {e.action for e in app_facade.list_audit_logs(ctx, PageRequest(page_size=50)).items}
    assert "model.trained" in actions


def _artifact_path(container: Container, org_id: UUID, model_id: UUID) -> str:
    with container.unit_of_work() as uow:
        uow.bind_org(org_id)
        model = SqlMlModelRepository(uow.session).get(org_id, model_id)
        assert model is not None
        return model.artifact_path


def test_promotion_keeps_exactly_one_production(
    app_container: Container, app_facade: AppFacade, ctx: AuthContext
) -> None:
    _seed_labeled(app_container, ctx.org_id)
    service = _service(app_container)
    v1 = service.train_model(ctx, TrainRequest())
    v2 = service.train_model(ctx, TrainRequest())

    service.promote_model(ctx, v1.id)
    service.promote_model(ctx, v2.id)

    with app_container.unit_of_work() as uow:
        uow.bind_org(ctx.org_id)
        repo = SqlMlModelRepository(uow.session)
        production = repo.get_production(ctx.org_id, ModelType.CHURN)
        production_version = production.version if production is not None else None
        statuses = {m.version: m.status for m in repo.list_by_type(ctx.org_id, ModelType.CHURN)}
    assert production_version == 2
    assert statuses == {2: ModelStatus.PRODUCTION, 1: ModelStatus.ARCHIVED}
    actions = {e.action for e in app_facade.list_audit_logs(ctx, PageRequest(page_size=50)).items}
    assert "model.promoted" in actions


def test_facade_train_raises_on_insufficient_data(app_facade: AppFacade, ctx: AuthContext) -> None:
    # The container's service uses the production minimum (500 rows); an org with
    # no feature history cannot train.
    with pytest.raises(InsufficientDataError):
        app_facade.train_churn_model(ctx, TrainRequest())
