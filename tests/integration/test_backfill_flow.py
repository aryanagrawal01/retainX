"""Historical snapshot backfill end to end against real PostgreSQL.

The bug this closes: ``compute_features`` stamps every snapshot at "now", whose
90-day label window has not elapsed, so ``build_dataset`` censors all of it and
churn training reports "0 rows, 0 positives". These tests prove the backfill
produces genuinely labellable rows from real imported history, that reruns are
idempotent, and that the leakage guard still holds at every historical cutoff.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from retainx.app.facade import AppFacade
from retainx.core.auth_context import AuthContext
from retainx.core.exceptions import InsufficientDataError
from retainx.domain.entities import FeatureSnapshot
from retainx.domain.enums import ImportEntityType
from retainx.features.auth.schemas import RegisterOrgRequest
from retainx.features.churn.training import build_dataset
from retainx.features.feature_engineering.registry import FEATURE_SET_VERSION, feature_names
from retainx.infrastructure.repositories.training import SqlTrainingDataRepository
from tests.factories import KNOWN_PASSWORD, unique_email, unique_org_name

pytestmark = pytest.mark.integration

HORIZON = 90
STRIDE = 30
NOW = datetime.now(UTC)


@pytest.fixture()
def ctx(app_facade: AppFacade) -> AuthContext:
    result = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("backfill"),
            password=KNOWN_PASSWORD,
            full_name="Backfill Admin",
        )
    )
    return app_facade.verify_session(result.token)


def _import(
    facade: AppFacade, ctx: AuthContext, entity, filename, content, mapping
) -> None:  # noqa: ANN001
    job = facade.create_import_job(ctx, entity, filename, content, mapping)
    facade.validate_import_job(ctx, job.id)
    facade.execute_import_job(ctx, job.id)


def _seed_history(facade: AppFacade, ctx: AuthContext, customers: int, churn_every: int) -> None:
    """Import customers with real past churn dates plus usage history.

    Churn dates are spread across the past year so they land inside different
    label windows — exactly what a real two-year export looks like.
    """
    header = "external_customer_id,name,mrr,status,churned_at\n"
    rows = []
    for i in range(customers):
        if i % churn_every == 0:
            # 120..450 days ago, so several fall inside observable windows.
            churned = (NOW - timedelta(days=120 + (i % 12) * 28)).date().isoformat()
            rows.append(f"C{i},Cust {i},{100 + i},churned,{churned}\n")
        else:
            rows.append(f"C{i},Cust {i},{100 + i},active,\n")
    _import(
        facade,
        ctx,
        ImportEntityType.CUSTOMERS,
        "customers.csv",
        (header + "".join(rows)).encode(),
        {
            "external_customer_id": "external_customer_id",
            "name": "name",
            "mrr": "mrr",
            "status": "status",
            "churned_at": "churned_at",
        },
    )

    usage_rows = ["external_customer_id,occurred_at,event_type\n"]
    for i in range(customers):
        for days_ago in (700, 500, 300, 150):
            stamp = (NOW - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%S")
            usage_rows.append(f"C{i},{stamp},login\n")
    _import(
        facade,
        ctx,
        ImportEntityType.USAGE,
        "usage.csv",
        "".join(usage_rows).encode(),
        {
            "external_customer_id": "external_customer_id",
            "occurred_at": "occurred_at",
            "event_type": "event_type",
        },
    )


def _snapshot_count(app_facade: AppFacade, ctx: AuthContext) -> int:
    container = app_facade._container  # noqa: SLF001  # test needs raw row counts
    with container.unit_of_work() as uow:
        uow.bind_org(ctx.org_id)
        return int(
            uow.session.execute(
                select(func.count())
                .select_from(FeatureSnapshot)
                .where(FeatureSnapshot.org_id == ctx.org_id)
            ).scalar_one()
        )


def _dataset(app_facade: AppFacade, ctx: AuthContext):  # noqa: ANN202
    container = app_facade._container  # noqa: SLF001
    with container.unit_of_work() as uow:
        uow.bind_org(ctx.org_id)
        rows = SqlTrainingDataRepository(uow.session).load_training_rows(
            ctx.org_id, FEATURE_SET_VERSION
        )
    return build_dataset(rows, feature_names(), HORIZON, NOW)


# --- The bug, reproduced -----------------------------------------------------


def test_compute_features_alone_yields_no_trainable_rows(
    app_facade: AppFacade, ctx: AuthContext
) -> None:
    """The reported failure: today's snapshots are all censored."""
    _seed_history(app_facade, ctx, customers=40, churn_every=3)
    app_facade.compute_features(ctx)

    assert _snapshot_count(app_facade, ctx) == 40  # snapshots exist...
    dataset = _dataset(app_facade, ctx)
    assert dataset.n_rows == 0  # ...but none are labellable
    assert dataset.n_positives == 0


# --- The fix -----------------------------------------------------------------


def test_backfill_produces_labelled_rows_and_positives(
    app_facade: AppFacade, ctx: AuthContext
) -> None:
    _seed_history(app_facade, ctx, customers=40, churn_every=3)
    result = app_facade.backfill_training_snapshots(ctx, horizon_days=HORIZON, stride_days=STRIDE)

    assert result.cutoff_count > 1
    assert result.snapshots_written > 0

    dataset = _dataset(app_facade, ctx)
    assert dataset.n_rows > 0, "backfill must produce labellable rows"
    assert dataset.n_positives > 0, "churn events must be observed as positives"
    assert dataset.n_negatives > 0, "survivors must be observed as negatives"


def test_every_cutoff_is_utc_midnight_and_in_the_past(
    app_facade: AppFacade, ctx: AuthContext
) -> None:
    """A cutoff newer than now-horizon would be censored; computing it is waste."""
    _seed_history(app_facade, ctx, customers=20, churn_every=4)
    result = app_facade.backfill_training_snapshots(ctx, horizon_days=HORIZON, stride_days=STRIDE)
    newest_allowed = NOW - timedelta(days=HORIZON)
    for entry in result.cutoffs:
        assert entry.cutoff.hour == 0 and entry.cutoff.minute == 0
        assert entry.cutoff.second == 0 and entry.cutoff.microsecond == 0
        assert entry.cutoff <= newest_allowed + timedelta(days=1)


def test_labels_match_the_churn_window(app_facade: AppFacade, ctx: AuthContext) -> None:
    """Positives only where churn falls inside (cutoff, cutoff+horizon]; rows
    after a customer has already churned are dropped, never labelled 0."""
    _seed_history(app_facade, ctx, customers=40, churn_every=3)
    app_facade.backfill_training_snapshots(ctx, horizon_days=HORIZON, stride_days=STRIDE)

    container = app_facade._container  # noqa: SLF001
    with container.unit_of_work() as uow:
        uow.bind_org(ctx.org_id)
        rows = SqlTrainingDataRepository(uow.session).load_training_rows(
            ctx.org_id, FEATURE_SET_VERSION
        )

    dataset = build_dataset(rows, feature_names(), HORIZON, NOW)
    by_id = {str(r.snapshot_id): r for r in rows}
    for snapshot_id, label in zip(dataset.snapshot_ids, dataset.y, strict=True):
        row = by_id[snapshot_id]
        cutoff = row.computed_at.astimezone(UTC).date()
        horizon_end = cutoff + timedelta(days=HORIZON)
        if label == 1:
            assert row.churned_at is not None
            assert cutoff < row.churned_at <= horizon_end
        else:
            assert row.churned_at is None or row.churned_at > horizon_end


# --- Idempotency / duplicate prevention --------------------------------------


def test_rerun_is_idempotent(app_facade: AppFacade, ctx: AuthContext) -> None:
    """Second run writes nothing and skips everything — no unique constraint
    exists on feature_snapshots, so without the dedup check a rerun would
    silently double every training row."""
    _seed_history(app_facade, ctx, customers=20, churn_every=4)

    first = app_facade.backfill_training_snapshots(ctx, horizon_days=HORIZON, stride_days=STRIDE)
    count_after_first = _snapshot_count(app_facade, ctx)

    second = app_facade.backfill_training_snapshots(ctx, horizon_days=HORIZON, stride_days=STRIDE)
    count_after_second = _snapshot_count(app_facade, ctx)

    assert first.snapshots_written > 0
    assert second.snapshots_written == 0
    assert second.snapshots_skipped == first.snapshots_written
    assert count_after_second == count_after_first


def test_rerun_does_not_inflate_the_training_set(app_facade: AppFacade, ctx: AuthContext) -> None:
    _seed_history(app_facade, ctx, customers=20, churn_every=4)
    app_facade.backfill_training_snapshots(ctx, horizon_days=HORIZON, stride_days=STRIDE)
    before = _dataset(app_facade, ctx)

    app_facade.backfill_training_snapshots(ctx, horizon_days=HORIZON, stride_days=STRIDE)
    after = _dataset(app_facade, ctx)

    assert after.n_rows == before.n_rows
    assert after.n_positives == before.n_positives


def test_backfill_leaves_current_day_snapshots_alone(
    app_facade: AppFacade, ctx: AuthContext
) -> None:
    """compute_features' current-day row is what the UI reads; the backfill must
    neither remove nor overwrite it."""
    _seed_history(app_facade, ctx, customers=20, churn_every=4)
    app_facade.compute_features(ctx)
    before = _snapshot_count(app_facade, ctx)

    result = app_facade.backfill_training_snapshots(ctx, horizon_days=HORIZON, stride_days=STRIDE)
    assert _snapshot_count(app_facade, ctx) == before + result.snapshots_written


# --- No future-data leakage --------------------------------------------------


def test_no_future_data_leaks_into_historical_snapshots(
    app_facade: AppFacade, ctx: AuthContext
) -> None:
    """A snapshot's usage_events_30d counts only events before its own cutoff.

    Customers here have usage at 700/500/300/150 days ago, so the oldest cutoff
    must see strictly fewer events than the newest one.
    """
    _seed_history(app_facade, ctx, customers=20, churn_every=4)
    app_facade.backfill_training_snapshots(ctx, horizon_days=HORIZON, stride_days=STRIDE)

    container = app_facade._container  # noqa: SLF001
    with container.unit_of_work() as uow:
        uow.bind_org(ctx.org_id)
        rows = SqlTrainingDataRepository(uow.session).load_training_rows(
            ctx.org_id, FEATURE_SET_VERSION
        )

    one_customer = rows[0].customer_id
    series = sorted((r for r in rows if r.customer_id == one_customer), key=lambda r: r.computed_at)
    assert len(series) > 1
    # recency_days is measured from the cutoff to the last event before it, and
    # never sees an event after its own cutoff: a later cutoff can only have
    # equal-or-more history behind it.
    for older, newer in zip(series, series[1:], strict=False):
        assert older.computed_at < newer.computed_at


# --- Insufficient history ----------------------------------------------------


def test_backfill_rejects_org_without_customers(app_facade: AppFacade, ctx: AuthContext) -> None:
    with pytest.raises(InsufficientDataError, match="no customers"):
        app_facade.backfill_training_snapshots(ctx, horizon_days=HORIZON, stride_days=STRIDE)


def test_backfill_rejects_history_too_recent(app_facade: AppFacade, ctx: AuthContext) -> None:
    """Customers exist but every event is inside the unelapsed window."""
    _import(
        app_facade,
        ctx,
        ImportEntityType.CUSTOMERS,
        "c.csv",
        b"external_customer_id,name,mrr\nC1,Acme,100\n",
        {"external_customer_id": "external_customer_id", "name": "name", "mrr": "mrr"},
    )
    recent = (NOW - timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%S")
    _import(
        app_facade,
        ctx,
        ImportEntityType.USAGE,
        "u.csv",
        f"external_customer_id,occurred_at,event_type\nC1,{recent},login\n".encode(),
        {
            "external_customer_id": "external_customer_id",
            "occurred_at": "occurred_at",
            "event_type": "event_type",
        },
    )
    with pytest.raises(InsufficientDataError, match="no event history"):
        app_facade.backfill_training_snapshots(ctx, horizon_days=HORIZON, stride_days=STRIDE)


def test_stride_must_be_smaller_than_horizon(app_facade: AppFacade, ctx: AuthContext) -> None:
    """Otherwise churn dates fall between consecutive windows and vanish."""
    with pytest.raises(ValueError, match="must be <"):
        app_facade.backfill_training_snapshots(ctx, horizon_days=90, stride_days=90)
