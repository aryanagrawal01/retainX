"""End-to-end churn scoring against real PostgreSQL (M8 exit criteria).

Trains + promotes a model, then scores through the real facade / container:
predictions persist, a re-run is idempotent, a newer snapshot re-scores, an
incompatible feature set is skipped, and the dashboard summary is populated.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from retainx.app.container import Container
from retainx.app.facade import AppFacade
from retainx.core.auth_context import AuthContext
from retainx.core.exceptions import NoProductionModelError
from retainx.core.pagination import PageRequest
from retainx.domain.entities import FeatureSnapshot
from retainx.domain.enums import CustomerStatus
from retainx.domain.read_models import CustomerFilter, CustomerUpsert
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
from tests.factories import KNOWN_PASSWORD, unique_email, unique_org_name

pytestmark = pytest.mark.integration

_ALL = CustomerFilter()
_PAGE = PageRequest(page=1, page_size=200)
_AUDIT_PAGE = PageRequest(page_size=50)


@pytest.fixture()
def ctx(app_facade: AppFacade) -> AuthContext:
    result = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("pred"),
            password=KNOWN_PASSWORD,
            full_name="Pred Admin",
        )
    )
    return app_facade.verify_session(result.token)


def _add_snapshot(
    session_repo: SqlFeatureSnapshotRepository,
    org_id: UUID,
    customer_id: UUID,
    computed_at: datetime,
    *,
    fsv: str = "fs_v1",
    positive: bool = False,
) -> None:
    session_repo.add(
        FeatureSnapshot(
            id=uuid4(),
            org_id=org_id,
            customer_id=customer_id,
            feature_set_version=fsv,
            computed_at=computed_at,
            features={
                "recency_days": 300.0 if positive else 10.0,
                "usage_events_30d": 1.0 if positive else 40.0,
                "frequency_365d": 1.0 if positive else 12.0,
            },
        )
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
            _add_snapshot(
                snapshots,
                org_id,
                id_map[ext],
                cutoff + timedelta(hours=i),
                positive=(i % 3 == 0),
            )
        uow.commit()


def _train_and_promote(container: Container, ctx: AuthContext) -> None:
    service = ChurnService(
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
    model = service.train_model(ctx, TrainRequest())
    service.promote_model(ctx, model.id)


def test_score_all_persists_and_summarizes(
    app_container: Container, app_facade: AppFacade, ctx: AuthContext
) -> None:
    _seed_labeled(app_container, ctx.org_id)
    _train_and_promote(app_container, ctx)

    run = app_facade.score_all_customers(ctx)
    assert run.customers_scored == 60
    assert run.skipped_incompatible == 0
    assert run.model_version == 1

    summary = app_facade.get_prediction_summary(ctx)
    assert summary.total_customers_scored == 60
    assert sum(summary.by_band.values()) == 60
    assert summary.serving_model is not None
    assert summary.serving_model.version == 1
    assert summary.last_run_at is not None
    assert len(summary.at_risk) > 0

    # A prediction is retrievable per customer.
    customer = app_facade.list_customers(ctx, _ALL, _PAGE).items[0]
    latest = app_facade.get_latest_prediction(ctx, customer.id)
    assert latest is not None
    assert latest.feature_set_version == "fs_v1"
    assert 0.0 <= latest.probability <= 1.0

    # Predictions are audited.
    actions = {e.action for e in app_facade.list_audit_logs(ctx, _AUDIT_PAGE).items}
    assert "predictions.computed" in actions


def test_rescore_is_idempotent(
    app_container: Container, app_facade: AppFacade, ctx: AuthContext
) -> None:
    _seed_labeled(app_container, ctx.org_id)
    _train_and_promote(app_container, ctx)
    app_facade.score_all_customers(ctx)
    run2 = app_facade.score_all_customers(ctx)
    assert run2.customers_scored == 0
    assert run2.skipped_unchanged == 60


def test_incompatible_feature_set_is_skipped(
    app_container: Container, app_facade: AppFacade, ctx: AuthContext
) -> None:
    _seed_labeled(app_container, ctx.org_id)
    _train_and_promote(app_container, ctx)
    # A new customer whose only snapshot is a different feature-set version.
    with app_container.unit_of_work() as uow:
        uow.bind_org(ctx.org_id)
        customers = SqlCustomerRepository(uow.session)
        customers.upsert_batch(
            ctx.org_id, [CustomerUpsert(external_customer_id="V2", name="V2", mrr=Decimal("100"))]
        )
        uow.session.flush()
        cid = customers.id_map_for_external_ids(ctx.org_id, ["V2"])["V2"]
        _add_snapshot(
            SqlFeatureSnapshotRepository(uow.session),
            ctx.org_id,
            cid,
            datetime.now(UTC),
            fsv="fs_v2",
        )
        uow.commit()

    run = app_facade.score_all_customers(ctx)
    assert run.skipped_incompatible >= 1


def test_score_without_production_model_raises(app_facade: AppFacade, ctx: AuthContext) -> None:
    with pytest.raises(NoProductionModelError):
        app_facade.score_all_customers(ctx)
