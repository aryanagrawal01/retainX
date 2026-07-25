"""Campaign repositories against real PostgreSQL: lifecycle listing, member
enrollment, and tenant scoping.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from retainx.app.container import Container
from retainx.app.facade import AppFacade
from retainx.core.pagination import PageRequest
from retainx.domain.entities import ActionCatalog, Campaign, CampaignMember
from retainx.domain.enums import ActionCategory, CampaignOutcome, CampaignStatus
from retainx.domain.read_models import CustomerUpsert
from retainx.features.auth.schemas import RegisterOrgRequest
from retainx.infrastructure.repositories import (
    SqlActionCatalogRepository,
    SqlCampaignMemberRepository,
    SqlCampaignRepository,
    SqlCustomerRepository,
    SqlUserRepository,
)
from tests.factories import KNOWN_PASSWORD, unique_email, unique_org_name

pytestmark = pytest.mark.integration

NOW = datetime(2026, 7, 20, 12, 0, tzinfo=UTC)


@pytest.fixture()
def org_id(app_facade: AppFacade) -> UUID:
    result = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("camprepo"),
            password=KNOWN_PASSWORD,
            full_name="Campaign Repo Admin",
        )
    )
    return result.organization.id


def _seed_action_and_owner(container: Container, org_id: UUID) -> tuple[UUID, UUID]:
    action = ActionCatalog(
        id=uuid4(),
        org_id=org_id,
        code="email",
        name="Retention email",
        category=ActionCategory.TOUCH,
        default_cost=Decimal("5.00"),
        default_success_prob=Decimal("0.10000"),
        parameters_schema={},
        is_active=True,
    )
    with container.unit_of_work() as uow:
        uow.bind_org(org_id)
        SqlActionCatalogRepository(uow.session).add(action)
        owner_id = SqlUserRepository(uow.session).list_page(org_id, PageRequest()).items[0].id
        uow.commit()
    return action.id, owner_id


def _campaign(org_id: UUID, action_id: UUID, owner_id: UUID, *, status: CampaignStatus) -> Campaign:
    return Campaign(
        id=uuid4(),
        org_id=org_id,
        name="Test campaign",
        objective=None,
        action_id=action_id,
        action_params={},
        cohort_filter={},
        budget=Decimal("1000.00"),
        cost_per_customer=Decimal("10.00"),
        status=status,
        owner_id=owner_id,
    )


def test_list_page_filters_by_status(app_container: Container, org_id: UUID) -> None:
    action_id, owner_id = _seed_action_and_owner(app_container, org_id)
    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        repo = SqlCampaignRepository(uow.session)
        repo.add(_campaign(org_id, action_id, owner_id, status=CampaignStatus.DRAFT))
        repo.add(_campaign(org_id, action_id, owner_id, status=CampaignStatus.ACTIVE))
        uow.commit()

    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        repo = SqlCampaignRepository(uow.session)
        all_total = repo.list_page(org_id, PageRequest()).total
        active_page = repo.list_page(org_id, PageRequest(), status=CampaignStatus.ACTIVE)
        active_total = active_page.total
        active_status = active_page.items[0].status

    assert all_total == 2
    assert active_total == 1
    assert active_status is CampaignStatus.ACTIVE


def test_member_enrollment_and_outcome_counts(app_container: Container, org_id: UUID) -> None:
    action_id, owner_id = _seed_action_and_owner(app_container, org_id)
    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        SqlCustomerRepository(uow.session).upsert_batch(
            org_id,
            [
                CustomerUpsert(external_customer_id="A", name="A", mrr=Decimal("100")),
                CustomerUpsert(external_customer_id="B", name="B", mrr=Decimal("200")),
            ],
        )
        uow.session.flush()  # sessions are not autoflushed (session.py)
        customers = SqlCustomerRepository(uow.session)
        cust_a = customers.get_by_external_id(org_id, "A")
        cust_b = customers.get_by_external_id(org_id, "B")
        assert cust_a is not None and cust_b is not None
        cust_a_id, cust_b_id = cust_a.id, cust_b.id

        campaign = _campaign(org_id, action_id, owner_id, status=CampaignStatus.ACTIVE)
        SqlCampaignRepository(uow.session).add(campaign)
        uow.session.flush()

        members_repo = SqlCampaignMemberRepository(uow.session)
        members_repo.add_batch(
            [
                CampaignMember(
                    id=uuid4(),
                    org_id=org_id,
                    campaign_id=campaign.id,
                    customer_id=cust_a_id,
                    baseline_churn_prob=Decimal("0.30000"),
                    baseline_mrr=Decimal("100.00"),
                    outcome=CampaignOutcome.RETAINED,
                ),
                CampaignMember(
                    id=uuid4(),
                    org_id=org_id,
                    campaign_id=campaign.id,
                    customer_id=cust_b_id,
                    baseline_churn_prob=Decimal("0.60000"),
                    baseline_mrr=Decimal("200.00"),
                    outcome=CampaignOutcome.CHURNED,
                ),
            ]
        )
        uow.commit()
        campaign_id = campaign.id

    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        members_repo = SqlCampaignMemberRepository(uow.session)
        members = members_repo.list_for_campaign(org_id, campaign_id)
        counts = dict(members_repo.count_by_outcome(org_id, campaign_id))

    assert len(members) == 2
    assert counts == {"retained": 1, "churned": 1}


def test_campaigns_are_tenant_scoped(app_facade: AppFacade, app_container: Container) -> None:
    org_a = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("campa"),
            password=KNOWN_PASSWORD,
            full_name="A",
        )
    ).organization.id
    org_b = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("campb"),
            password=KNOWN_PASSWORD,
            full_name="B",
        )
    ).organization.id
    action_id, owner_id = _seed_action_and_owner(app_container, org_a)
    with app_container.unit_of_work() as uow:
        uow.bind_org(org_a)
        SqlCampaignRepository(uow.session).add(
            _campaign(org_a, action_id, owner_id, status=CampaignStatus.DRAFT)
        )
        uow.commit()

    with app_container.unit_of_work() as uow:
        uow.bind_org(org_b)
        page = SqlCampaignRepository(uow.session).list_page(org_b, PageRequest())
    assert page.total == 0
