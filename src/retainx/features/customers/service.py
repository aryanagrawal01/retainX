"""CustomerService: read access to the customer domain (FR-DASH-03 core).

Enrichment (health, churn, CLV, timeline) is layered on in later milestones;
M3 delivers the list, detail, and status aggregate that the import pipeline
populates. All reads are org-scoped and gated by CUSTOMER_VIEW (all roles).
"""

from __future__ import annotations

from collections.abc import Callable
from uuid import UUID

from sqlalchemy.orm import Session

from retainx.core.auth_context import AuthContext
from retainx.core.authz import AccessGuard, Permission
from retainx.core.exceptions import NotFoundError
from retainx.core.pagination import Page, PageRequest
from retainx.domain.interfaces.repositories import CustomerRepository
from retainx.domain.interfaces.uow import UnitOfWorkFactory
from retainx.domain.read_models import CustomerFilter
from retainx.features.customers.schemas import (
    CustomerDTO,
    CustomerStatsDTO,
    CustomerSummaryDTO,
)

CustomerRepoFactory = Callable[[Session], CustomerRepository]


class CustomerService:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        customers: CustomerRepoFactory,
        guard: AccessGuard,
    ) -> None:
        self._uow_factory = uow_factory
        self._customers = customers
        self._guard = guard

    def list_customers(
        self, ctx: AuthContext, filter_: CustomerFilter, page: PageRequest
    ) -> Page[CustomerSummaryDTO]:
        self._guard.require(ctx, Permission.CUSTOMER_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            result = self._customers(uow.session).search(ctx.org_id, filter_, page)
            return Page(
                items=tuple(CustomerSummaryDTO.from_entity(c) for c in result.items),
                total=result.total,
                page=result.page,
                page_size=result.page_size,
            )

    def get_customer(self, ctx: AuthContext, customer_id: UUID) -> CustomerDTO:
        self._guard.require(ctx, Permission.CUSTOMER_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            customer = self._customers(uow.session).get(ctx.org_id, customer_id)
            if customer is None:
                raise NotFoundError("Customer", str(customer_id))
            return CustomerDTO.from_entity(customer)

    def stats(self, ctx: AuthContext) -> CustomerStatsDTO:
        self._guard.require(ctx, Permission.CUSTOMER_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            by_status = dict(self._customers(uow.session).count_by_status(ctx.org_id))
            return CustomerStatsDTO(total=sum(by_status.values()), by_status=by_status)
