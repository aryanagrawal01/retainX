"""RoiScenario repository against real PostgreSQL: persistence, retrieval,
and tenant scoping."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from retainx.app.container import Container
from retainx.app.facade import AppFacade
from retainx.core.pagination import PageRequest
from retainx.domain.entities import RoiScenario
from retainx.features.auth.schemas import RegisterOrgRequest
from retainx.infrastructure.repositories import SqlRoiScenarioRepository, SqlUserRepository
from tests.factories import KNOWN_PASSWORD, unique_email, unique_org_name

pytestmark = pytest.mark.integration

NOW = datetime(2026, 7, 20, 12, 0, tzinfo=UTC)


@pytest.fixture()
def org_id(app_facade: AppFacade) -> UUID:
    result = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("roirepo"),
            password=KNOWN_PASSWORD,
            full_name="ROI Repo Admin",
        )
    )
    return result.organization.id


def _scenario(org_id: UUID, created_by: UUID) -> RoiScenario:
    return RoiScenario(
        id=uuid4(),
        org_id=org_id,
        name="Test scenario",
        created_by=created_by,
        inputs={"action_code": "email", "cost_per_customer": "10"},
        results={"cohort_size": 5, "base_uplift": 0.2},
    )


def test_add_and_get(app_container: Container, org_id: UUID) -> None:
    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        owner_id = SqlUserRepository(uow.session).list_page(org_id, PageRequest()).items[0].id
        repo = SqlRoiScenarioRepository(uow.session)
        repo.add(_scenario(org_id, owner_id))
        uow.commit()

    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        repo = SqlRoiScenarioRepository(uow.session)
        all_scenarios = repo.list_all(org_id)
        assert len(all_scenarios) == 1
        fetched = repo.get(org_id, all_scenarios[0].id)
        assert fetched is not None
        assert fetched.name == "Test scenario"


def test_scenarios_are_tenant_scoped(app_facade: AppFacade, app_container: Container) -> None:
    org_a = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("roia"),
            password=KNOWN_PASSWORD,
            full_name="A",
        )
    ).organization.id
    org_b = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("roib"),
            password=KNOWN_PASSWORD,
            full_name="B",
        )
    ).organization.id

    with app_container.unit_of_work() as uow:
        uow.bind_org(org_a)
        owner_id = SqlUserRepository(uow.session).list_page(org_a, PageRequest()).items[0].id
        SqlRoiScenarioRepository(uow.session).add(_scenario(org_a, owner_id))
        uow.commit()

    with app_container.unit_of_work() as uow:
        uow.bind_org(org_b)
        scenarios = SqlRoiScenarioRepository(uow.session).list_all(org_b)
    assert scenarios == []
