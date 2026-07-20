"""Customer DTOs."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from retainx.domain.entities import Customer
from retainx.domain.enums import CustomerStatus


class CustomerSummaryDTO(BaseModel):
    """Compact row for the customer list."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    external_customer_id: str
    name: str
    email: str | None
    region: str | None
    product: str | None
    mrr: Decimal
    status: CustomerStatus

    @classmethod
    def from_entity(cls, customer: Customer) -> CustomerSummaryDTO:
        return cls(
            id=customer.id,
            external_customer_id=customer.external_customer_id,
            name=customer.name,
            email=customer.email,
            region=customer.region,
            product=customer.product,
            mrr=customer.mrr,
            status=customer.status,
        )


class CustomerDTO(BaseModel):
    """Full customer record (customer 360 core; enriched in later milestones)."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    external_customer_id: str
    name: str
    email: str | None
    phone: str | None
    region: str | None
    country: str | None
    product: str | None
    plan: str | None
    signup_date: date | None
    mrr: Decimal
    contract_end_date: date | None
    status: CustomerStatus
    churned_at: date | None
    attributes: dict[str, Any]

    @classmethod
    def from_entity(cls, customer: Customer) -> CustomerDTO:
        return cls(
            id=customer.id,
            external_customer_id=customer.external_customer_id,
            name=customer.name,
            email=customer.email,
            phone=customer.phone,
            region=customer.region,
            country=customer.country,
            product=customer.product,
            plan=customer.plan,
            signup_date=customer.signup_date,
            mrr=customer.mrr,
            contract_end_date=customer.contract_end_date,
            status=customer.status,
            churned_at=customer.churned_at,
            attributes=dict(customer.attributes),
        )


class CustomerStatsDTO(BaseModel):
    """Aggregate counts for the customer list header."""

    model_config = ConfigDict(frozen=True)

    total: int
    by_status: dict[str, int]
