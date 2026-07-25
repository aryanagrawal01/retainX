"""Seed a realistic demo organization end to end (M16 "seed-demo-data polish").

Registers one organization, imports customers and five event streams through
the real import pipeline, then drives every analytics stage through the
application facade exactly as an operator would: features, health,
segmentation, churn + CLV training/promotion/scoring, revenue risk,
recommendations, and one campaign carried through to a recorded outcome.

Feature snapshots feeding model training are seeded directly with backdated
`computed_at` timestamps (the same technique every training/scoring test in
this repo uses) rather than produced by `compute_features`, because a churn
model needs its 90-day label window to have already elapsed relative to
"now" -- `compute_features` always computes as of the current moment, so it
alone cannot produce a trainable historical dataset. `compute_features` is
still called for real, for the current-day feature vectors the UI reads.

Usage:
    DATABASE_URL=postgresql+psycopg://retainx:retainx@localhost:5432/retainx \\
    JWT_SECRET=... python scripts/seed_demo_data.py [--customers 600]
"""

from __future__ import annotations

import argparse
import random
import sys
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

from retainx.app.container import Container
from retainx.app.facade import AppFacade
from retainx.config.settings import load_settings
from retainx.core.exceptions import RetainXError
from retainx.domain.entities import FeatureSnapshot
from retainx.domain.enums import CampaignOutcome, ImportEntityType
from retainx.features.auth.schemas import RegisterOrgRequest
from retainx.features.campaigns.schemas import CohortFilterDTO, CreateCampaignRequest
from retainx.features.churn.schemas import TrainRequest
from retainx.features.clv.schemas import ClvTrainRequest
from retainx.infrastructure.repositories import SqlCustomerRepository

_SEED = 20260101
_REGIONS = ("NA", "EMEA", "APAC")
_PRODUCTS = ("Core", "Pro", "Enterprise")
_PLANS = ("Monthly", "Annual")
_CUSTOMER_MAPPING = {
    "external_customer_id": "external_customer_id",
    "name": "name",
    "email": "email",
    "region": "region",
    "product": "product",
    "plan": "plan",
    "signup_date": "signup_date",
    "mrr": "mrr",
    "status": "status",
    "churned_at": "churned_at",
}
_TRANSACTION_MAPPING = {
    "external_customer_id": "external_customer_id",
    "occurred_at": "occurred_at",
    "amount": "amount",
    "type": "type",
}
_USAGE_MAPPING = {
    "external_customer_id": "external_customer_id",
    "occurred_at": "occurred_at",
    "event_type": "event_type",
    "quantity": "quantity",
}
_TICKET_MAPPING = {
    "external_customer_id": "external_customer_id",
    "opened_at": "opened_at",
    "severity": "severity",
    "sentiment": "sentiment",
}
_PAYMENT_MAPPING = {
    "external_customer_id": "external_customer_id",
    "due_date": "due_date",
    "paid_date": "paid_date",
    "amount": "amount",
    "status": "status",
}
_NPS_MAPPING = {
    "external_customer_id": "external_customer_id",
    "responded_at": "responded_at",
    "score": "score",
}


@dataclass
class _DemoCustomer:
    external_id: str
    name: str
    region: str
    product: str
    plan: str
    mrr: Decimal
    signup_date: date
    healthy: bool
    churned: bool
    churned_at: date | None


def _build_customers(rng: random.Random, count: int, now: date) -> list[_DemoCustomer]:
    """The churn/CLV trainers assemble their as-of dataset from a fixed
    historical cutoff (~400 days ago, see ``_seed_training_snapshots``) plus a
    90-day horizon: a customer only counts as a training *positive* if
    ``churned_at`` falls inside ``(cutoff, cutoff + 90 days]``. So every
    churned demo customer is deliberately given a ``churned_at`` inside that
    window (310-400 days ago) rather than a recent date -- a recent
    ``churned_at`` would (correctly) be labeled a *negative* at that older
    cutoff, since the customer was still active back then."""
    customers: list[_DemoCustomer] = []
    for i in range(count):
        healthy = rng.random() < 0.7
        churned = not healthy and rng.random() < 0.55
        if churned:
            signup = now - timedelta(days=rng.randint(450, 900))
            churned_at = now - timedelta(days=rng.randint(310, 400))
        else:
            signup = now - timedelta(days=rng.randint(60, 730))
            churned_at = None
        customers.append(
            _DemoCustomer(
                external_id=f"CUST{i:05d}",
                name=f"Demo Customer {i}",
                region=rng.choice(_REGIONS),
                product=rng.choice(_PRODUCTS),
                plan=rng.choice(_PLANS),
                mrr=Decimal(rng.randint(50, 2000)),
                signup_date=signup,
                healthy=healthy,
                churned=churned,
                churned_at=churned_at,
            )
        )
    return customers


def _customers_csv(customers: list[_DemoCustomer]) -> bytes:
    header = (
        "external_customer_id,name,email,region,product,plan,signup_date," "mrr,status,churned_at\n"
    )
    lines = [header]
    for c in customers:
        status = "churned" if c.churned else "active"
        churned_at = c.churned_at.isoformat() if c.churned_at else ""
        lines.append(
            f"{c.external_id},{c.name},{c.external_id.lower()}@demo.example,{c.region},"
            f"{c.product},{c.plan},{c.signup_date.isoformat()},{c.mrr},{status},{churned_at}\n"
        )
    return "".join(lines).encode()


def _event_window(c: _DemoCustomer, now: datetime) -> tuple[datetime, datetime]:
    start = datetime.combine(c.signup_date, datetime.min.time(), tzinfo=UTC)
    end = datetime.combine(c.churned_at, datetime.min.time(), tzinfo=UTC) if c.churned_at else now
    return start, end


def _transactions_csv(customers: list[_DemoCustomer], rng: random.Random, now: datetime) -> bytes:
    lines = ["external_customer_id,occurred_at,amount,type\n"]
    for c in customers:
        start, end = _event_window(c, now)
        months = max(1, int((end - start).days / 30))
        for m in range(months):
            occurred = start + timedelta(days=30 * m + rng.randint(0, 5))
            if occurred >= now:
                break
            kind = "renewal" if m > 0 else "purchase"
            lines.append(f"{c.external_id},{occurred.isoformat()},{c.mrr},{kind}\n")
    return "".join(lines).encode()


def _usage_csv(customers: list[_DemoCustomer], rng: random.Random, now: datetime) -> bytes:
    lines = ["external_customer_id,occurred_at,event_type,quantity\n"]
    for c in customers:
        start, end = _event_window(c, now)
        weekly_events = 8 if c.healthy else 2
        weeks = max(1, int((end - start).days / 7))
        for w in range(weeks):
            week_start = start + timedelta(days=7 * w)
            for _ in range(rng.randint(0, weekly_events)):
                occurred = week_start + timedelta(days=rng.randint(0, 6), hours=rng.randint(0, 23))
                if occurred >= now or occurred >= end:
                    continue
                lines.append(
                    f"{c.external_id},{occurred.isoformat()},feature_use,{rng.randint(1, 5)}\n"
                )
    return "".join(lines).encode()


def _tickets_csv(customers: list[_DemoCustomer], rng: random.Random, now: datetime) -> bytes:
    lines = ["external_customer_id,opened_at,severity,sentiment\n"]
    for c in customers:
        start, end = _event_window(c, now)
        ticket_count = rng.randint(2, 6) if not c.healthy else rng.randint(0, 2)
        for _ in range(ticket_count):
            span_days = max(1, (end - start).days)
            opened = start + timedelta(days=rng.randint(0, span_days))
            if opened >= now:
                continue
            severities = (
                ("low", "medium", "high", "critical") if not c.healthy else ("low", "medium")
            )
            sentiments = ("negative", "neutral") if not c.healthy else ("neutral", "positive")
            severity = rng.choice(severities)
            sentiment = rng.choice(sentiments)
            lines.append(f"{c.external_id},{opened.isoformat()},{severity},{sentiment}\n")
    return "".join(lines).encode()


def _payments_csv(customers: list[_DemoCustomer], rng: random.Random, now: datetime) -> bytes:
    lines = ["external_customer_id,due_date,paid_date,amount,status\n"]
    for c in customers:
        start, end = _event_window(c, now)
        months = max(1, int((end - start).days / 30))
        for m in range(months):
            due = (start + timedelta(days=30 * m)).date()
            if datetime.combine(due, datetime.min.time(), tzinfo=UTC) >= now:
                break
            late = (not c.healthy) and rng.random() < 0.3
            paid = due + timedelta(days=rng.randint(5, 20)) if late else due
            status = "late" if late else "paid"
            lines.append(f"{c.external_id},{due.isoformat()},{paid.isoformat()},{c.mrr},{status}\n")
    return "".join(lines).encode()


def _nps_csv(customers: list[_DemoCustomer], rng: random.Random, now: datetime) -> bytes:
    lines = ["external_customer_id,responded_at,score\n"]
    for c in customers:
        if rng.random() < 0.4:
            continue
        start, end = _event_window(c, now)
        span_days = max(1, (end - start).days)
        responded = (start + timedelta(days=rng.randint(0, span_days))).date()
        if datetime.combine(responded, datetime.min.time(), tzinfo=UTC) >= now:
            continue
        score = rng.randint(0, 5) if not c.healthy else rng.randint(6, 10)
        lines.append(f"{c.external_id},{responded.isoformat()},{score}\n")
    return "".join(lines).encode()


def _import(
    facade: AppFacade,
    ctx,
    entity_type: ImportEntityType,
    filename: str,
    content: bytes,
    mapping: dict[str, str],
) -> None:
    job = facade.create_import_job(ctx, entity_type, filename, content, mapping)
    facade.validate_import_job(ctx, job.id)
    result = facade.execute_import_job(ctx, job.id)
    print(f"  {filename}: {result.status.value} ({result.valid_rows} rows)")


def _seed_training_snapshots(
    container: Container, ctx, customers: list[_DemoCustomer], rng: random.Random
) -> None:
    """Backdated feature snapshots so churn/CLV training has a fully-elapsed
    label window relative to "now" (see module docstring)."""
    cutoff = datetime.now(UTC) - timedelta(days=400)
    with container.unit_of_work() as uow:
        uow.bind_org(ctx.org_id)
        customer_repo = SqlCustomerRepository(uow.session)
        for i, c in enumerate(customers):
            row = customer_repo.get_by_external_id(ctx.org_id, c.external_id)
            if row is None:
                continue
            positive = c.churned
            features = {
                "recency_days": rng.uniform(180.0, 365.0) if positive else rng.uniform(1.0, 30.0),
                "usage_events_30d": rng.uniform(0.0, 5.0) if positive else rng.uniform(20.0, 80.0),
                "frequency_365d": rng.uniform(1.0, 4.0) if positive else rng.uniform(20.0, 60.0),
                "support_tickets_90d": rng.uniform(2.0, 6.0) if positive else rng.uniform(0.0, 1.0),
                "mrr": float(c.mrr),
            }
            uow.session.add(
                FeatureSnapshot(
                    id=uuid4(),
                    org_id=ctx.org_id,
                    customer_id=row.id,
                    feature_set_version="fs_v1",
                    computed_at=cutoff + timedelta(hours=i),
                    features=features,
                )
            )
        uow.commit()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--customers", type=int, default=600)
    parser.add_argument("--org-name", default="RetainX Demo Co")
    parser.add_argument("--email", default="demo-admin@retainx.example")
    parser.add_argument("--password", default="DemoPass123!Seed")
    args = parser.parse_args()

    settings = load_settings()
    container = Container(settings=settings)
    facade = AppFacade(container)
    rng = random.Random(_SEED)
    now = datetime.now(UTC)

    try:
        print(f"Registering organization {args.org_name!r} ...")
        result = facade.register_organization(
            RegisterOrgRequest(
                organization_name=args.org_name,
                email=args.email,
                password=args.password,
                full_name="Demo Admin",
            )
        )
        ctx = facade.verify_session(result.token)

        print(f"Generating {args.customers} customers + 5 event streams ...")
        customers = _build_customers(rng, args.customers, now.date())

        print("Importing customers ...")
        _import(
            facade,
            ctx,
            ImportEntityType.CUSTOMERS,
            "customers.csv",
            _customers_csv(customers),
            _CUSTOMER_MAPPING,
        )
        print("Importing transactions ...")
        _import(
            facade,
            ctx,
            ImportEntityType.TRANSACTIONS,
            "transactions.csv",
            _transactions_csv(customers, rng, now),
            _TRANSACTION_MAPPING,
        )
        print("Importing usage events ...")
        _import(
            facade,
            ctx,
            ImportEntityType.USAGE,
            "usage.csv",
            _usage_csv(customers, rng, now),
            _USAGE_MAPPING,
        )
        print("Importing support tickets ...")
        _import(
            facade,
            ctx,
            ImportEntityType.TICKETS,
            "tickets.csv",
            _tickets_csv(customers, rng, now),
            _TICKET_MAPPING,
        )
        print("Importing payments ...")
        _import(
            facade,
            ctx,
            ImportEntityType.PAYMENTS,
            "payments.csv",
            _payments_csv(customers, rng, now),
            _PAYMENT_MAPPING,
        )
        print("Importing NPS responses ...")
        _import(
            facade,
            ctx,
            ImportEntityType.NPS,
            "nps.csv",
            _nps_csv(customers, rng, now),
            _NPS_MAPPING,
        )

        print("Computing current-day feature vectors ...")
        facade.compute_features(ctx)

        print("Seeding historical training snapshots (churn + CLV) ...")
        _seed_training_snapshots(container, ctx, customers, rng)

        print("Running health scoring ...")
        facade.run_health_scoring(ctx)

        print("Running segmentation (RFM, value tiers, behavioral) ...")
        facade.run_rfm_segmentation(ctx)
        facade.run_value_segmentation(ctx)
        facade.run_behavioral_segmentation(ctx)

        print("Training + promoting a churn model ...")
        churn_model = facade.train_churn_model(ctx, TrainRequest())
        facade.promote_model(ctx, churn_model.id)
        print(f"  churn model v{churn_model.version}, roc_auc={churn_model.metrics.roc_auc:.3f}")

        print("Scoring all customers ...")
        run = facade.score_all_customers(ctx)
        print(f"  scored {run.customers_scored} customers")

        print("Training + promoting a CLV model ...")
        clv_model = facade.train_clv_model(ctx, ClvTrainRequest())
        facade.promote_clv_model(ctx, clv_model.id)
        facade.predict_all_clv(ctx)

        print("Computing revenue-at-risk snapshot ...")
        facade.compute_revenue_risk_snapshot(ctx)

        print("Generating recommendations ...")
        rec_run = facade.generate_recommendations_batch(ctx)
        print(
            f"  {rec_run.total_recommendations} recommendation(s) for "
            f"{rec_run.customers_with_recommendations} customer(s)"
        )

        print("Building and running one demo campaign ...")
        campaign = facade.create_campaign(
            ctx,
            CreateCampaignRequest(
                name="Q1 Win-Back Campaign",
                action_code="email",
                budget=Decimal("5000"),
                cost_per_customer=Decimal("5"),
                cohort_filter=CohortFilterDTO(),
            ),
        )
        facade.submit_campaign_for_approval(ctx, campaign.id)
        facade.approve_campaign(ctx, campaign.id, "Looks good for the demo.")
        activated = facade.activate_campaign(ctx, campaign.id)
        members = facade.list_campaign_members(ctx, campaign.id)
        for member in members[: max(1, len(members) // 3)]:
            facade.record_campaign_contact(ctx, member.id)
            facade.record_campaign_action_delivered(ctx, member.id)
            outcome = CampaignOutcome.RETAINED if rng.random() < 0.6 else CampaignOutcome.CHURNED
            facade.record_campaign_outcome(ctx, member.id, outcome)
        print(f"  campaign activated with {activated.member_count} member(s)")

        print()
        print("=" * 72)
        print("Demo organization ready.")
        print(f"  Organization: {args.org_name}")
        print(f"  Admin email:  {args.email}")
        print(f"  Password:     {args.password}")
        print("=" * 72)
        return 0
    except RetainXError as exc:
        print(f"Seeding failed: {exc}", file=sys.stderr)
        return 1
    finally:
        container.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
