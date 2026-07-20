"""Plain value objects that are part of repository contracts.

These are not ORM entities and not feature DTOs — they are the typed inputs
and read-models the repository protocols exchange with services
(ARCHITECTURE.md section 14).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from retainx.domain.enums import (
    CustomerStatus,
    PaymentStatus,
    Sentiment,
    TicketSeverity,
    TransactionType,
)


@dataclass(frozen=True, slots=True)
class CustomerFilter:
    """Search/filter criteria for the customer list (FR-DASH, FR-IMP)."""

    query: str | None = None  # matches name / email / external id
    status: CustomerStatus | None = None
    region: str | None = None
    product: str | None = None


@dataclass(frozen=True, slots=True)
class CustomerUpsert:
    """A validated customer row ready to insert or update by external id."""

    external_customer_id: str
    name: str
    mrr: Decimal
    email: str | None = None
    phone: str | None = None
    region: str | None = None
    country: str | None = None
    product: str | None = None
    plan: str | None = None
    signup_date: date | None = None
    contract_end_date: date | None = None
    status: CustomerStatus = CustomerStatus.ACTIVE
    churned_at: date | None = None
    attributes: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class UpsertResult:
    """Outcome of a batch upsert."""

    inserted: int
    updated: int

    @property
    def total(self) -> int:
        return self.inserted + self.updated


@dataclass(frozen=True, slots=True)
class TransactionInsert:
    external_customer_id: str
    occurred_at: datetime
    amount: Decimal
    type: TransactionType
    product: str | None = None


@dataclass(frozen=True, slots=True)
class UsageEventInsert:
    external_customer_id: str
    occurred_at: datetime
    event_type: str
    quantity: Decimal = Decimal("1")


@dataclass(frozen=True, slots=True)
class SupportTicketInsert:
    external_customer_id: str
    opened_at: datetime
    closed_at: datetime | None = None
    severity: TicketSeverity | None = None
    category: str | None = None
    sentiment: Sentiment | None = None
    is_complaint: bool = False


@dataclass(frozen=True, slots=True)
class PaymentInsert:
    external_customer_id: str
    due_date: date
    amount: Decimal
    status: PaymentStatus
    paid_date: date | None = None


@dataclass(frozen=True, slots=True)
class NpsResponseInsert:
    external_customer_id: str
    responded_at: date
    score: int
    comment: str | None = None


@dataclass(frozen=True, slots=True)
class InsertResult:
    """Outcome of an append-only event batch insert."""

    inserted: int
    # External customer ids in the file that matched no existing customer;
    # these rows are skipped (reported to the user, not silently dropped).
    unmatched_external_ids: tuple[str, ...] = ()
