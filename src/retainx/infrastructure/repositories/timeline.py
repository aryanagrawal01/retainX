"""Customer 360 timeline: a merged, sorted view across the five append-only
event streams for one customer (FR-DASH-03). Read-only — assembled at query
time from tables ``EventRepository`` already writes; no new table."""

from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from retainx.domain.entities import NpsResponse, Payment, SupportTicket, Transaction, UsageEvent
from retainx.domain.read_models import TimelineEntry


def _as_datetime(value: date) -> datetime:
    if isinstance(value, datetime):
        return value
    return datetime(value.year, value.month, value.day, tzinfo=UTC)


class SqlCustomerTimelineRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def list_for_customer(
        self, org_id: UUID, customer_id: UUID, limit: int = 50
    ) -> list[TimelineEntry]:
        entries: list[TimelineEntry] = []

        transactions = self._session.execute(
            select(Transaction)
            .where(Transaction.org_id == org_id, Transaction.customer_id == customer_id)
            .order_by(Transaction.occurred_at.desc())
            .limit(limit)
        ).scalars()
        for t in transactions:
            entries.append(
                TimelineEntry(
                    kind="transaction",
                    occurred_at=t.occurred_at,
                    summary=f"{t.type.value.title()} — ${t.amount:,.2f}",
                    detail={"amount": float(t.amount), "type": t.type.value, "product": t.product},
                )
            )

        usage_events = self._session.execute(
            select(UsageEvent)
            .where(UsageEvent.org_id == org_id, UsageEvent.customer_id == customer_id)
            .order_by(UsageEvent.occurred_at.desc())
            .limit(limit)
        ).scalars()
        for u in usage_events:
            entries.append(
                TimelineEntry(
                    kind="usage_event",
                    occurred_at=u.occurred_at,
                    summary=f"{u.event_type} × {u.quantity:g}",
                    detail={"event_type": u.event_type, "quantity": float(u.quantity)},
                )
            )

        tickets = self._session.execute(
            select(SupportTicket)
            .where(SupportTicket.org_id == org_id, SupportTicket.customer_id == customer_id)
            .order_by(SupportTicket.opened_at.desc())
            .limit(limit)
        ).scalars()
        for s in tickets:
            severity = s.severity.value if s.severity else "unspecified"
            entries.append(
                TimelineEntry(
                    kind="support_ticket",
                    occurred_at=s.opened_at,
                    summary=f"Ticket ({severity}) — {s.category or 'uncategorized'}",
                    detail={
                        "severity": severity,
                        "category": s.category,
                        "is_complaint": s.is_complaint,
                        "sentiment": s.sentiment.value if s.sentiment else None,
                        "closed_at": s.closed_at.isoformat() if s.closed_at else None,
                    },
                )
            )

        payments = self._session.execute(
            select(Payment)
            .where(Payment.org_id == org_id, Payment.customer_id == customer_id)
            .order_by(Payment.due_date.desc())
            .limit(limit)
        ).scalars()
        for p in payments:
            entries.append(
                TimelineEntry(
                    kind="payment",
                    occurred_at=_as_datetime(p.due_date),
                    summary=f"Payment {p.status.value} — ${p.amount:,.2f}",
                    detail={
                        "amount": float(p.amount),
                        "status": p.status.value,
                        "paid_date": p.paid_date.isoformat() if p.paid_date else None,
                    },
                )
            )

        nps = self._session.execute(
            select(NpsResponse)
            .where(NpsResponse.org_id == org_id, NpsResponse.customer_id == customer_id)
            .order_by(NpsResponse.responded_at.desc())
            .limit(limit)
        ).scalars()
        for n in nps:
            entries.append(
                TimelineEntry(
                    kind="nps_response",
                    occurred_at=_as_datetime(n.responded_at),
                    summary=f"NPS score {n.score}",
                    detail={"score": n.score, "comment": n.comment},
                )
            )

        entries.sort(key=lambda e: e.occurred_at, reverse=True)
        return entries[:limit]
