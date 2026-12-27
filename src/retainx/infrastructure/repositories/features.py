"""Feature-engineering repositories: source loading and snapshot storage."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from retainx.domain.entities import (
    Customer,
    FeatureSnapshot,
    NpsResponse,
    Payment,
    SupportTicket,
    Transaction,
    UsageEvent,
)
from retainx.domain.read_models import (
    FeatureInputs,
    NpsRow,
    OrderRow,
    PaymentRow,
    TicketRow,
    UsageRow,
)
from retainx.infrastructure.repositories.base import OrgScopedRepository


class SqlFeatureSourceRepository:
    """Loads every customer's source events for an org in six queries (no N+1),
    filtered in SQL to strictly before the as-of cutoff."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def load_inputs(self, org_id: UUID, as_of: datetime) -> list[FeatureInputs]:
        cutoff_date = as_of.date()

        transactions: dict[UUID, list[OrderRow]] = defaultdict(list)
        for cust_id, occurred_at, amount, txn_type in self._session.execute(
            select(
                Transaction.customer_id,
                Transaction.occurred_at,
                Transaction.amount,
                Transaction.type,
            ).where(Transaction.org_id == org_id, Transaction.occurred_at < as_of)
        ):
            transactions[cust_id].append(OrderRow(occurred_at, amount, txn_type))

        usage: dict[UUID, list[UsageRow]] = defaultdict(list)
        for cust_id, occurred_at, event_type in self._session.execute(
            select(UsageEvent.customer_id, UsageEvent.occurred_at, UsageEvent.event_type).where(
                UsageEvent.org_id == org_id, UsageEvent.occurred_at < as_of
            )
        ):
            usage[cust_id].append(UsageRow(occurred_at, event_type))

        tickets: dict[UUID, list[TicketRow]] = defaultdict(list)
        for cust_id, opened_at, closed_at, is_complaint, sentiment in self._session.execute(
            select(
                SupportTicket.customer_id,
                SupportTicket.opened_at,
                SupportTicket.closed_at,
                SupportTicket.is_complaint,
                SupportTicket.sentiment,
            ).where(SupportTicket.org_id == org_id, SupportTicket.opened_at < as_of)
        ):
            tickets[cust_id].append(TicketRow(opened_at, closed_at, is_complaint, sentiment))

        payments: dict[UUID, list[PaymentRow]] = defaultdict(list)
        for cust_id, due_date, paid_date, status in self._session.execute(
            select(Payment.customer_id, Payment.due_date, Payment.paid_date, Payment.status).where(
                Payment.org_id == org_id, Payment.due_date < cutoff_date
            )
        ):
            payments[cust_id].append(PaymentRow(due_date, paid_date, status))

        nps: dict[UUID, list[NpsRow]] = defaultdict(list)
        for cust_id, responded_at, score in self._session.execute(
            select(NpsResponse.customer_id, NpsResponse.responded_at, NpsResponse.score).where(
                NpsResponse.org_id == org_id, NpsResponse.responded_at < cutoff_date
            )
        ):
            nps[cust_id].append(NpsRow(responded_at, score))

        inputs: list[FeatureInputs] = []
        for cust_id, signup_date, contract_end_date, customer_mrr, plan in self._session.execute(
            select(
                Customer.id,
                Customer.signup_date,
                Customer.contract_end_date,
                Customer.mrr,
                Customer.plan,
            ).where(Customer.org_id == org_id)
        ):
            inputs.append(
                FeatureInputs(
                    customer_id=cust_id,
                    signup_date=signup_date,
                    contract_end_date=contract_end_date,
                    mrr=customer_mrr,
                    plan=plan,
                    transactions=tuple(transactions.get(cust_id, ())),
                    usage=tuple(usage.get(cust_id, ())),
                    tickets=tuple(tickets.get(cust_id, ())),
                    payments=tuple(payments.get(cust_id, ())),
                    nps=tuple(nps.get(cust_id, ())),
                )
            )
        return inputs


class SqlFeatureSnapshotRepository(OrgScopedRepository[FeatureSnapshot]):
    def __init__(self, session: Session) -> None:
        super().__init__(session, FeatureSnapshot)

    def add(self, snapshot: FeatureSnapshot) -> None:
        self._session.add(snapshot)

    def existing_keys(
        self, org_id: UUID, feature_set_version: str, cutoffs: Sequence[datetime]
    ) -> set[tuple[UUID, datetime]]:
        """``(customer_id, computed_at)`` pairs already stored for these cutoffs.

        The backfill loads this once and skips any pair it finds, which is what
        makes a rerun idempotent. There is no unique constraint on
        ``feature_snapshots`` (rows are append-only by design, FR-FE-02), so
        without this check a second run would silently double every training
        row.
        """
        if not cutoffs:
            return set()
        rows = self._session.execute(
            select(FeatureSnapshot.customer_id, FeatureSnapshot.computed_at).where(
                FeatureSnapshot.org_id == org_id,
                FeatureSnapshot.feature_set_version == feature_set_version,
                FeatureSnapshot.computed_at.in_(tuple(cutoffs)),
            )
        )
        return {(customer_id, computed_at) for customer_id, computed_at in rows}

    def latest_for_customer(self, org_id: UUID, customer_id: UUID) -> FeatureSnapshot | None:
        return self._session.execute(
            self._scoped(org_id)
            .where(FeatureSnapshot.customer_id == customer_id)
            .order_by(FeatureSnapshot.computed_at.desc(), FeatureSnapshot.id.desc())
            .limit(1)
        ).scalar_one_or_none()

    def latest_computed_at(self, org_id: UUID) -> datetime | None:
        return self._session.execute(
            select(FeatureSnapshot.computed_at)
            .where(FeatureSnapshot.org_id == org_id)
            .order_by(FeatureSnapshot.computed_at.desc())
            .limit(1)
        ).scalar_one_or_none()

    def latest_per_customer(self, org_id: UUID) -> list[tuple[UUID, dict[str, Any]]]:
        # DISTINCT ON keeps the most recent snapshot per customer in one pass.
        stmt = (
            select(FeatureSnapshot.customer_id, FeatureSnapshot.features)
            .where(FeatureSnapshot.org_id == org_id)
            .distinct(FeatureSnapshot.customer_id)
            .order_by(FeatureSnapshot.customer_id, FeatureSnapshot.computed_at.desc())
        )
        return [(customer_id, features) for customer_id, features in self._session.execute(stmt)]

    def latest_full_per_customer(self, org_id: UUID) -> list[FeatureSnapshot]:
        # The most recent full snapshot row per customer (id + feature-set
        # version + features), the input to a scoring run.
        stmt = (
            self._scoped(org_id)
            .distinct(FeatureSnapshot.customer_id)
            .order_by(
                FeatureSnapshot.customer_id,
                FeatureSnapshot.computed_at.desc(),
                FeatureSnapshot.id.desc(),
            )
        )
        return list(self._session.execute(stmt).scalars().all())
