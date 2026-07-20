"""Canonical import schemas: the target fields for each entity type (FR-IMP-02).

One ``EntitySpec`` per :class:`ImportEntityType` declares the canonical fields,
their types, whether they are required, and any range/enum constraints. Source
columns are mapped onto these field names; validation and coercion are driven
entirely by these specs so there is a single source of truth for the import
contract.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from retainx.domain.enums import (
    CustomerStatus,
    ImportEntityType,
    PaymentStatus,
    Sentiment,
    TicketSeverity,
    TransactionType,
)


class FieldType(StrEnum):
    STRING = "string"
    DECIMAL = "decimal"
    INTEGER = "integer"
    DATE = "date"
    DATETIME = "datetime"
    BOOLEAN = "boolean"
    ENUM = "enum"


@dataclass(frozen=True, slots=True)
class FieldSpec:
    name: str
    field_type: FieldType
    required: bool = False
    enum_values: tuple[str, ...] | None = None
    min_value: float | None = None
    max_value: float | None = None

    @property
    def label(self) -> str:
        return self.name.replace("_", " ").title()


@dataclass(frozen=True, slots=True)
class EntitySpec:
    entity_type: ImportEntityType
    fields: tuple[FieldSpec, ...]
    # Only customers carry unmapped source columns into a JSON attributes bag.
    allow_extra_as_attributes: bool = False
    # Field whose duplicate values within one file are flagged (FR-IMP-03).
    dedupe_field: str | None = None

    @property
    def field_names(self) -> tuple[str, ...]:
        return tuple(f.name for f in self.fields)

    @property
    def required_fields(self) -> tuple[str, ...]:
        return tuple(f.name for f in self.fields if f.required)

    def field(self, name: str) -> FieldSpec:
        for spec in self.fields:
            if spec.name == name:
                return spec
        raise KeyError(name)


def _enum_values(enum_type: type[StrEnum]) -> tuple[str, ...]:
    return tuple(member.value for member in enum_type)


_CUSTOMER = EntitySpec(
    entity_type=ImportEntityType.CUSTOMERS,
    allow_extra_as_attributes=True,
    dedupe_field="external_customer_id",
    fields=(
        FieldSpec("external_customer_id", FieldType.STRING, required=True),
        FieldSpec("name", FieldType.STRING, required=True),
        FieldSpec("email", FieldType.STRING),
        FieldSpec("phone", FieldType.STRING),
        FieldSpec("region", FieldType.STRING),
        FieldSpec("country", FieldType.STRING),
        FieldSpec("product", FieldType.STRING),
        FieldSpec("plan", FieldType.STRING),
        FieldSpec("signup_date", FieldType.DATE),
        FieldSpec("mrr", FieldType.DECIMAL, min_value=0),
        FieldSpec("contract_end_date", FieldType.DATE),
        FieldSpec("status", FieldType.ENUM, enum_values=_enum_values(CustomerStatus)),
        FieldSpec("churned_at", FieldType.DATE),
    ),
)

_TRANSACTIONS = EntitySpec(
    entity_type=ImportEntityType.TRANSACTIONS,
    fields=(
        FieldSpec("external_customer_id", FieldType.STRING, required=True),
        FieldSpec("occurred_at", FieldType.DATETIME, required=True),
        FieldSpec("amount", FieldType.DECIMAL, required=True),
        FieldSpec(
            "type",
            FieldType.ENUM,
            required=True,
            enum_values=_enum_values(TransactionType),
        ),
        FieldSpec("product", FieldType.STRING),
    ),
)

_USAGE = EntitySpec(
    entity_type=ImportEntityType.USAGE,
    fields=(
        FieldSpec("external_customer_id", FieldType.STRING, required=True),
        FieldSpec("occurred_at", FieldType.DATETIME, required=True),
        FieldSpec("event_type", FieldType.STRING, required=True),
        FieldSpec("quantity", FieldType.DECIMAL, min_value=0),
    ),
)

_TICKETS = EntitySpec(
    entity_type=ImportEntityType.TICKETS,
    fields=(
        FieldSpec("external_customer_id", FieldType.STRING, required=True),
        FieldSpec("opened_at", FieldType.DATETIME, required=True),
        FieldSpec("closed_at", FieldType.DATETIME),
        FieldSpec("severity", FieldType.ENUM, enum_values=_enum_values(TicketSeverity)),
        FieldSpec("category", FieldType.STRING),
        FieldSpec("sentiment", FieldType.ENUM, enum_values=_enum_values(Sentiment)),
        FieldSpec("is_complaint", FieldType.BOOLEAN),
    ),
)

_PAYMENTS = EntitySpec(
    entity_type=ImportEntityType.PAYMENTS,
    fields=(
        FieldSpec("external_customer_id", FieldType.STRING, required=True),
        FieldSpec("due_date", FieldType.DATE, required=True),
        FieldSpec("paid_date", FieldType.DATE),
        FieldSpec("amount", FieldType.DECIMAL, required=True),
        FieldSpec(
            "status",
            FieldType.ENUM,
            required=True,
            enum_values=_enum_values(PaymentStatus),
        ),
    ),
)

_NPS = EntitySpec(
    entity_type=ImportEntityType.NPS,
    fields=(
        FieldSpec("external_customer_id", FieldType.STRING, required=True),
        FieldSpec("responded_at", FieldType.DATE, required=True),
        FieldSpec("score", FieldType.INTEGER, required=True, min_value=0, max_value=10),
        FieldSpec("comment", FieldType.STRING),
    ),
)

SPECS: dict[ImportEntityType, EntitySpec] = {
    ImportEntityType.CUSTOMERS: _CUSTOMER,
    ImportEntityType.TRANSACTIONS: _TRANSACTIONS,
    ImportEntityType.USAGE: _USAGE,
    ImportEntityType.TICKETS: _TICKETS,
    ImportEntityType.PAYMENTS: _PAYMENTS,
    ImportEntityType.NPS: _NPS,
}


def spec_for(entity_type: ImportEntityType) -> EntitySpec:
    return SPECS[entity_type]
