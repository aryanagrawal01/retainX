"""Build typed read-model records from coerced field values.

The validation engine produces a ``{field_name: typed_value}`` dict per valid
row; these builders turn that dict into the read-model object the repositories
consume. Defaults for optional fields (mrr, quantity, status, ...) are applied
here, once.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from retainx.domain.enums import (
    CustomerStatus,
    ImportEntityType,
    PaymentStatus,
    Sentiment,
    TicketSeverity,
    TransactionType,
)
from retainx.domain.read_models import (
    CustomerUpsert,
    NpsResponseInsert,
    PaymentInsert,
    SupportTicketInsert,
    TransactionInsert,
    UsageEventInsert,
)


def _decimal_or(value: Any, default: Decimal) -> Decimal:
    return value if isinstance(value, Decimal) else default


def _build_customer(values: dict[str, Any], attributes: dict[str, Any]) -> CustomerUpsert:
    status = values.get("status")
    return CustomerUpsert(
        external_customer_id=values["external_customer_id"],
        name=values["name"],
        email=values.get("email"),
        phone=values.get("phone"),
        region=values.get("region"),
        country=values.get("country"),
        product=values.get("product"),
        plan=values.get("plan"),
        signup_date=values.get("signup_date"),
        mrr=_decimal_or(values.get("mrr"), Decimal("0")),
        contract_end_date=values.get("contract_end_date"),
        status=CustomerStatus(status) if status else CustomerStatus.ACTIVE,
        churned_at=values.get("churned_at"),
        attributes=attributes,
    )


def _build_transaction(values: dict[str, Any], _attributes: dict[str, Any]) -> TransactionInsert:
    return TransactionInsert(
        external_customer_id=values["external_customer_id"],
        occurred_at=values["occurred_at"],
        amount=values["amount"],
        type=TransactionType(values["type"]),
        product=values.get("product"),
    )


def _build_usage(values: dict[str, Any], _attributes: dict[str, Any]) -> UsageEventInsert:
    return UsageEventInsert(
        external_customer_id=values["external_customer_id"],
        occurred_at=values["occurred_at"],
        event_type=values["event_type"],
        quantity=_decimal_or(values.get("quantity"), Decimal("1")),
    )


def _build_ticket(values: dict[str, Any], _attributes: dict[str, Any]) -> SupportTicketInsert:
    severity = values.get("severity")
    sentiment = values.get("sentiment")
    complaint = values.get("is_complaint")
    return SupportTicketInsert(
        external_customer_id=values["external_customer_id"],
        opened_at=values["opened_at"],
        closed_at=values.get("closed_at"),
        severity=TicketSeverity(severity) if severity else None,
        category=values.get("category"),
        sentiment=Sentiment(sentiment) if sentiment else None,
        is_complaint=bool(complaint) if complaint is not None else False,
    )


def _build_payment(values: dict[str, Any], _attributes: dict[str, Any]) -> PaymentInsert:
    return PaymentInsert(
        external_customer_id=values["external_customer_id"],
        due_date=values["due_date"],
        paid_date=values.get("paid_date"),
        amount=values["amount"],
        status=PaymentStatus(values["status"]),
    )


def _build_nps(values: dict[str, Any], _attributes: dict[str, Any]) -> NpsResponseInsert:
    return NpsResponseInsert(
        external_customer_id=values["external_customer_id"],
        responded_at=values["responded_at"],
        score=values["score"],
        comment=values.get("comment"),
    )


_BUILDERS = {
    ImportEntityType.CUSTOMERS: _build_customer,
    ImportEntityType.TRANSACTIONS: _build_transaction,
    ImportEntityType.USAGE: _build_usage,
    ImportEntityType.TICKETS: _build_ticket,
    ImportEntityType.PAYMENTS: _build_payment,
    ImportEntityType.NPS: _build_nps,
}


def build_record(
    entity_type: ImportEntityType, values: dict[str, Any], attributes: dict[str, Any]
) -> Any:
    """Build the read-model record for one validated row."""
    return _BUILDERS[entity_type](values, attributes)
