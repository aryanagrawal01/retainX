"""Model registry repository against real PostgreSQL (with RLS active).

Covers version monotonicity, production lookup/promotion, the partial unique
index that enforces one production model per type, and tenant scoping.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from retainx.app.container import Container
from retainx.app.facade import AppFacade
from retainx.domain.entities import MlModel
from retainx.domain.enums import ModelStatus, ModelType
from retainx.features.auth.schemas import RegisterOrgRequest
from retainx.infrastructure.repositories import SqlMlModelRepository
from tests.factories import KNOWN_PASSWORD, unique_email, unique_org_name

pytestmark = pytest.mark.integration

NOW = datetime(2026, 7, 20, 12, 0, tzinfo=UTC)


@pytest.fixture()
def org_id(app_facade: AppFacade) -> UUID:
    result = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("mlrepo"),
            password=KNOWN_PASSWORD,
            full_name="ML Repo Admin",
        )
    )
    return result.organization.id


def _model(org_id: UUID, version: int, status: ModelStatus) -> MlModel:
    return MlModel(
        id=uuid4(),
        org_id=org_id,
        model_type=ModelType.CHURN,
        version=version,
        algorithm="logistic_regression",
        status=status,
        feature_set_version="fs_v1",
        hyperparameters={"seed": 42},
        metrics={"roc_auc": 0.81},
        training_rows=600,
        training_data_hash="a" * 64,
        artifact_path=f"{org_id}/models/churn_v{version}.joblib",
        trained_by=None,
        trained_at=NOW,
    )


class TestVersioningAndReads:
    def test_next_version_increments(self, app_container: Container, org_id: UUID) -> None:
        with app_container.unit_of_work() as uow:
            uow.bind_org(org_id)
            repo = SqlMlModelRepository(uow.session)
            assert repo.next_version(org_id, ModelType.CHURN) == 1
            repo.add(_model(org_id, 1, ModelStatus.STAGING))
            uow.commit()
        with app_container.unit_of_work() as uow:
            uow.bind_org(org_id)
            assert SqlMlModelRepository(uow.session).next_version(org_id, ModelType.CHURN) == 2

    def test_list_by_type_newest_version_first(
        self, app_container: Container, org_id: UUID
    ) -> None:
        with app_container.unit_of_work() as uow:
            uow.bind_org(org_id)
            repo = SqlMlModelRepository(uow.session)
            repo.add(_model(org_id, 1, ModelStatus.ARCHIVED))
            repo.add(_model(org_id, 2, ModelStatus.STAGING))
            uow.commit()
        with app_container.unit_of_work() as uow:
            uow.bind_org(org_id)
            versions = [
                m.version
                for m in SqlMlModelRepository(uow.session).list_by_type(org_id, ModelType.CHURN)
            ]
        assert versions == [2, 1]

    def test_get_production_and_update_status(self, app_container: Container, org_id: UUID) -> None:
        model = _model(org_id, 1, ModelStatus.STAGING)
        with app_container.unit_of_work() as uow:
            uow.bind_org(org_id)
            SqlMlModelRepository(uow.session).add(model)
            uow.commit()
        with app_container.unit_of_work() as uow:
            uow.bind_org(org_id)
            repo = SqlMlModelRepository(uow.session)
            assert repo.get_production(org_id, ModelType.CHURN) is None
            repo.update_status(org_id, model.id, ModelStatus.PRODUCTION)
            uow.commit()
        with app_container.unit_of_work() as uow:
            uow.bind_org(org_id)
            production = SqlMlModelRepository(uow.session).get_production(org_id, ModelType.CHURN)
            assert production is not None
            assert production.version == 1


def test_one_production_per_type_is_enforced(app_container: Container, org_id: UUID) -> None:
    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        SqlMlModelRepository(uow.session).add(_model(org_id, 1, ModelStatus.PRODUCTION))
        uow.commit()
    # A second production model of the same type violates the partial unique index.
    with pytest.raises(IntegrityError), app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        SqlMlModelRepository(uow.session).add(_model(org_id, 2, ModelStatus.PRODUCTION))
        uow.commit()


def test_registry_is_tenant_scoped(app_facade: AppFacade, app_container: Container) -> None:
    org_a = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("mla"),
            password=KNOWN_PASSWORD,
            full_name="A",
        )
    ).organization.id
    org_b = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("mlb"),
            password=KNOWN_PASSWORD,
            full_name="B",
        )
    ).organization.id

    model = _model(org_a, 1, ModelStatus.PRODUCTION)
    with app_container.unit_of_work() as uow:
        uow.bind_org(org_a)
        SqlMlModelRepository(uow.session).add(model)
        uow.commit()

    with app_container.unit_of_work() as uow:
        uow.bind_org(org_b)
        repo = SqlMlModelRepository(uow.session)
        # Org B sees none of org A's models, and its versions start fresh.
        assert repo.get(org_b, model.id) is None
        assert repo.list_by_type(org_b, ModelType.CHURN) == []
        assert repo.next_version(org_b, ModelType.CHURN) == 1
