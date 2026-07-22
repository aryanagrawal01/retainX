"""End-to-end segmentation against real PostgreSQL (M6 exit criteria).

Imports a spread of customers + transactions, computes features, then runs all
three schemes (RFM, value tiers, behavioral clustering) through the facade and
verifies assignments, per-scheme stats, that a customer holds exactly one
membership per scheme, that a rerun replaces rather than duplicates memberships,
and that the audit trail records each run.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from retainx.app.facade import AppFacade
from retainx.core.auth_context import AuthContext
from retainx.core.pagination import PageRequest
from retainx.domain.enums import ImportEntityType, SegmentScheme
from retainx.domain.read_models import CustomerFilter
from retainx.features.auth.schemas import RegisterOrgRequest
from tests.factories import KNOWN_PASSWORD, unique_email, unique_org_name

pytestmark = pytest.mark.integration

_CUSTOMER_COUNT = 12  # >= clustering's minimum sample size, with variance


@pytest.fixture()
def ctx(app_facade: AppFacade) -> AuthContext:
    result = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("seg"),
            password=KNOWN_PASSWORD,
            full_name="Seg Admin",
        )
    )
    return app_facade.verify_session(result.token)


def _import(
    facade: AppFacade, ctx: AuthContext, entity, filename, content, mapping
) -> None:  # noqa: ANN001
    job = facade.create_import_job(ctx, entity, filename, content, mapping)
    facade.validate_import_job(ctx, job.id)
    facade.execute_import_job(ctx, job.id)


def _seed(facade: AppFacade, ctx: AuthContext) -> None:
    """Twelve customers spanning active/high-value to lapsed/low-value, so every
    scheme has something to separate."""
    customer_rows = ["external_customer_id,name,mrr,plan,signup_date"]
    tx_rows = ["external_customer_id,occurred_at,amount,type"]
    now = datetime.now(UTC)
    for i in range(1, _CUSTOMER_COUNT + 1):
        ext = f"C{i}"
        mrr = 50 * i
        signup = (now - timedelta(days=30 * i)).strftime("%Y-%m-%d")
        customer_rows.append(f"{ext},Customer {i},{mrr},enterprise,{signup}")
        # Active third buys recently and often; the rest progressively lapse.
        days_ago = 5 if i <= 4 else (120 if i <= 8 else 300)
        purchases = 6 if i <= 4 else (3 if i <= 8 else 1)
        for p in range(purchases):
            when = (now - timedelta(days=days_ago + p * 10)).strftime("%Y-%m-%dT%H:%M:%S")
            tx_rows.append(f"{ext},{when},{mrr * 2},purchase")

    _import(
        facade,
        ctx,
        ImportEntityType.CUSTOMERS,
        "customers.csv",
        ("\n".join(customer_rows) + "\n").encode(),
        {
            "external_customer_id": "external_customer_id",
            "name": "name",
            "mrr": "mrr",
            "plan": "plan",
            "signup_date": "signup_date",
        },
    )
    _import(
        facade,
        ctx,
        ImportEntityType.TRANSACTIONS,
        "tx.csv",
        ("\n".join(tx_rows) + "\n").encode(),
        {
            "external_customer_id": "external_customer_id",
            "occurred_at": "occurred_at",
            "amount": "amount",
            "type": "type",
        },
    )
    facade.compute_features(ctx)


def test_full_segmentation_flow(app_facade: AppFacade, ctx: AuthContext) -> None:
    _seed(app_facade, ctx)

    rfm = app_facade.run_rfm_segmentation(ctx)
    value = app_facade.run_value_segmentation(ctx)
    behavioral = app_facade.run_behavioral_segmentation(ctx)

    assert rfm.scheme is SegmentScheme.RFM
    assert rfm.customers_assigned == _CUSTOMER_COUNT
    assert value.customers_assigned == _CUSTOMER_COUNT
    assert behavioral.customers_assigned == _CUSTOMER_COUNT
    assert rfm.segments >= 1 and value.segments >= 1 and behavioral.segments >= 1

    # Value tiers rank into four buckets for a spread this wide.
    value_stats = app_facade.get_segment_stats(ctx, SegmentScheme.VALUE)
    assert value_stats.total_customers == _CUSTOMER_COUNT
    assert sum(s.customer_count for s in value_stats.segments) == _CUSTOMER_COUNT

    # Segment definitions are listable per scheme.
    assert len(app_facade.list_segments(ctx, SegmentScheme.RFM)) == rfm.segments


def test_one_membership_per_scheme(app_facade: AppFacade, ctx: AuthContext) -> None:
    _seed(app_facade, ctx)
    app_facade.run_rfm_segmentation(ctx)
    app_facade.run_value_segmentation(ctx)
    app_facade.run_behavioral_segmentation(ctx)

    customer = app_facade.list_customers(ctx, CustomerFilter(), PageRequest()).items[0]
    memberships = app_facade.get_customer_segments(ctx, customer.id)
    schemes = [s.scheme for s in memberships.segments]
    # Exactly one membership per scheme, all three schemes present.
    assert sorted(schemes, key=lambda s: s.value) == sorted(SegmentScheme, key=lambda s: s.value)
    assert len(schemes) == len(set(schemes))


def test_rerun_replaces_memberships(app_facade: AppFacade, ctx: AuthContext) -> None:
    _seed(app_facade, ctx)
    app_facade.run_rfm_segmentation(ctx)
    first = app_facade.get_segment_stats(ctx, SegmentScheme.RFM).total_customers
    # Re-running the same scheme must not accumulate duplicate memberships.
    app_facade.run_rfm_segmentation(ctx)
    second = app_facade.get_segment_stats(ctx, SegmentScheme.RFM).total_customers
    assert first == second == _CUSTOMER_COUNT

    customer = app_facade.list_customers(ctx, CustomerFilter(), PageRequest()).items[0]
    rfm_memberships = [
        s
        for s in app_facade.get_customer_segments(ctx, customer.id).segments
        if s.scheme is SegmentScheme.RFM
    ]
    assert len(rfm_memberships) == 1


def test_segmentation_audit_trail(app_facade: AppFacade, ctx: AuthContext) -> None:
    _seed(app_facade, ctx)
    app_facade.run_rfm_segmentation(ctx)
    app_facade.run_value_segmentation(ctx)
    actions = {e.action for e in app_facade.list_audit_logs(ctx, PageRequest(page_size=50)).items}
    assert "segments.computed" in actions


def test_empty_org_runs_produce_no_segments(app_facade: AppFacade, ctx: AuthContext) -> None:
    # No customers imported: every scheme runs cleanly and assigns nobody.
    assert app_facade.run_rfm_segmentation(ctx).customers_assigned == 0
    assert app_facade.run_value_segmentation(ctx).customers_assigned == 0
    assert app_facade.run_behavioral_segmentation(ctx).customers_assigned == 0
    assert app_facade.get_segment_stats(ctx, SegmentScheme.RFM).total_customers == 0
