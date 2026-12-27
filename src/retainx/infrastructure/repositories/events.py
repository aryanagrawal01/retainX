"""Append-only event repository (transactions, usage, tickets, payments, NPS).

Every insert method resolves ``external_customer_id`` against a caller-supplied
id map; rows whose customer is unknown are collected as ``unmatched`` and never
inserted, so an events file referencing a not-yet-imported customer degrades to
a clear report rather than a foreign-key error.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from retainx.domain.entities import NpsResponse, Payment, SupportTicket, Transaction, UsageEvent
from retainx.domain.entities.base import Base
from retainx.domain.read_models import (
    InsertResult,
    NpsResponseInsert,
    PaymentInsert,
    SupportTicketInsert,
    TransactionInsert,
    UsageEventInsert,
)


class SqlEventRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def _insert(
        self,
        org_id: UUID,
        id_map: Mapping[str, UUID],
        rows: Sequence[object],
        external_id_of: Callable[[object], str],
        build: Callable[[UUID, UUID, object], Base],
    ) -> InsertResult:
        inserted = 0
        unmatched: list[str] = []
        for row in rows:
            external_id = external_id_of(row)
            customer_id = id_map.get(external_id)
            if customer_id is None:
                unmatched.append(external_id)
                continue
            self._session.add(build(org_id, customer_id, row))
            inserted += 1
        # Preserve order, drop duplicates for a tidy report.
        seen: dict[str, None] = dict.fromkeys(unmatched)
        return InsertResult(inserted=inserted, unmatched_external_ids=tuple(seen))

    def insert_transactions(
        self, org_id: UUID, id_map: Mapping[str, UUID], rows: Sequence[TransactionInsert]
    ) -> InsertResult:
        return self._insert(
            org_id,
            id_map,
            rows,
            lambda r: r.external_customer_id,  # type: ignore[attr-defined]
            _build_transaction,
        )

    def insert_usage_events(
        self, org_id: UUID, id_map: Mapping[str, UUID], rows: Sequence[UsageEventInsert]
    ) -> InsertResult:
        return self._insert(
            org_id,
            id_map,
            rows,
            lambda r: r.external_customer_id,  # type: ignore[attr-defined]
            _build_usage_event,
        )

    def insert_support_tickets(
        self, org_id: UUID, id_map: Mapping[str, UUID], rows: Sequence[SupportTicketInsert]
    ) -> InsertResult:
        return self._insert(
            org_id,
            id_map,
            rows,
            lambda r: r.external_customer_id,  # type: ignore[attr-defined]
            _build_support_ticket,
        )

    def insert_payments(
        self, org_id: UUID, id_map: Mapping[str, UUID], rows: Sequence[PaymentInsert]
    ) -> InsertResult:
        return self._insert(
            org_id,
            id_map,
            rows,
            lambda r: r.external_customer_id,  # type: ignore[attr-defined]
            _build_payment,
        )

    def insert_nps_responses(
        self, org_id: UUID, id_map: Mapping[str, UUID], rows: Sequence[NpsResponseInsert]
    ) -> InsertResult:
        return self._insert(
            org_id,
            id_map,
            rows,
            lambda r: r.external_customer_id,  # type: ignore[attr-defined]
            _build_nps_response,
        )


def _build_transaction(org_id: UUID, customer_id: UUID, row: object) -> Transaction:
    assert isinstance(row, TransactionInsert)
    return Transaction(
        id=uuid4(),
        org_id=org_id,
        customer_id=customer_id,
        occurred_at=row.occurred_at,
        amount=row.amount,
        type=row.type,
        product=row.product,
    )


def _build_usage_event(org_id: UUID, customer_id: UUID, row: object) -> UsageEvent:
    assert isinstance(row, UsageEventInsert)
    return UsageEvent(
        id=uuid4(),
        org_id=org_id,
        customer_id=customer_id,
        occurred_at=row.occurred_at,
        event_type=row.event_type,
        quantity=row.quantity,
    )


def _build_support_ticket(org_id: UUID, customer_id: UUID, row: object) -> SupportTicket:
    assert isinstance(row, SupportTicketInsert)
    return SupportTicket(
        id=uuid4(),
        org_id=org_id,
        customer_id=customer_id,
        opened_at=row.opened_at,
        closed_at=row.closed_at,
        severity=row.severity,
        category=row.category,
        sentiment=row.sentiment,
        is_complaint=row.is_complaint,
    )


def _build_payment(org_id: UUID, customer_id: UUID, row: object) -> Payment:
    assert isinstance(row, PaymentInsert)
    return Payment(
        id=uuid4(),
        org_id=org_id,
        customer_id=customer_id,
        due_date=row.due_date,
        paid_date=row.paid_date,
        amount=row.amount,
        status=row.status,
    )


def _build_nps_response(org_id: UUID, customer_id: UUID, row: object) -> NpsResponse:
    assert isinstance(row, NpsResponseInsert)
    return NpsResponse(
        id=uuid4(),
        org_id=org_id,
        customer_id=customer_id,
        responded_at=row.responded_at,
        score=row.score,
        comment=row.comment,
    )
