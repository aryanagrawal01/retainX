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
from uuid import UUID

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


# --- Feature-engineering source rows (M4) -----------------------------------
# Lightweight, already as-of filtered rows the feature registry consumes. Kept
# as plain value objects (not ORM entities) so feature computation is pure and
# detached-instance-safe.


@dataclass(frozen=True, slots=True)
class OrderRow:
    occurred_at: datetime
    amount: Decimal
    type: TransactionType


@dataclass(frozen=True, slots=True)
class UsageRow:
    occurred_at: datetime
    event_type: str


@dataclass(frozen=True, slots=True)
class TicketRow:
    opened_at: datetime
    closed_at: datetime | None
    is_complaint: bool
    sentiment: Sentiment | None


@dataclass(frozen=True, slots=True)
class PaymentRow:
    due_date: date
    paid_date: date | None
    status: PaymentStatus


@dataclass(frozen=True, slots=True)
class NpsRow:
    responded_at: date
    score: int


@dataclass(frozen=True, slots=True)
class FeatureInputs:
    """All source data for one customer, already filtered to strictly before
    the as-of cutoff by the repository (the leakage guard)."""

    customer_id: UUID
    signup_date: date | None
    contract_end_date: date | None
    mrr: Decimal
    plan: str | None
    transactions: tuple[OrderRow, ...] = ()
    usage: tuple[UsageRow, ...] = ()
    tickets: tuple[TicketRow, ...] = ()
    payments: tuple[PaymentRow, ...] = ()
    nps: tuple[NpsRow, ...] = ()


@dataclass(frozen=True, slots=True)
class FeatureComputationResult:
    """Outcome of a feature-engineering run."""

    customers_processed: int
    feature_set_version: str
    computed_at: datetime


# --- Churn training rows (M7) -----------------------------------------------
# One feature snapshot joined with its customer's churn outcome. The as-of
# labeling, censoring, and leakage guard are applied by the pure dataset builder
# (features/churn/training.py); the repository only assembles these raw rows.


@dataclass(frozen=True, slots=True)
class TrainingSnapshotRow:
    """A feature snapshot plus the churn outcome of its customer.

    ``computed_at`` is the as-of cutoff at which the features were computed;
    the label is derived from whether ``churned_at`` falls in the window after
    that cutoff, so features and labels never overlap in time.
    """

    snapshot_id: UUID
    customer_id: UUID
    feature_set_version: str
    computed_at: datetime
    features: dict[str, Any]
    customer_status: CustomerStatus
    churned_at: date | None


# --- CLV training rows (M9) --------------------------------------------------
# One feature snapshot plus the revenue realized by its customer in the
# following 365 days. Mirrors TrainingSnapshotRow's shape; the as-of censoring
# (window not yet fully elapsed) is applied downstream by the pure dataset
# builder (features/clv/training.py), exactly like churn's TrainingSnapshotRow.


@dataclass(frozen=True, slots=True)
class ClvTrainingSnapshotRow:
    """A feature snapshot plus the revenue-positive transaction total in the
    365 days strictly after ``computed_at`` — the CLV regression label."""

    snapshot_id: UUID
    customer_id: UUID
    feature_set_version: str
    computed_at: datetime
    features: dict[str, Any]
    forward_revenue_365d: Decimal


# --- Customer timeline (M13) --------------------------------------------------
# A read-only, merged-and-sorted view across the five append-only event
# streams (transactions, usage, tickets, payments, NPS) for one customer's
# Customer 360 timeline (FR-DASH-03). No new table: assembled at query time.


@dataclass(frozen=True, slots=True)
class TimelineEntry:
    kind: str  # "transaction" | "usage_event" | "support_ticket" | "payment" | "nps_response"
    occurred_at: datetime
    summary: str
    detail: dict[str, Any]
