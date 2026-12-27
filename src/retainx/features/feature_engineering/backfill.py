"""Historical feature-snapshot backfill helpers (pure).

Churn training needs snapshots whose label window has *already elapsed*: a row
is only labellable when ``computed_at + horizon <= now`` (see
``features/churn/training.py``). ``compute_features`` always computes as of the
current moment, so it alone can never produce a trainable set. This module
supplies the two pure pieces the backfill service needs:

``build_cutoffs``
    A fixed calendar grid, normalised to UTC midnight so reruns land on exactly
    the same timestamps and stay idempotent.

``narrow_inputs``
    Re-filters an already-loaded ``FeatureInputs`` down to a *older* cutoff.
    The repository's ``load_inputs`` costs six full table scans per call, so the
    service loads once at the newest cutoff and narrows in memory for each
    older one. **The comparisons here must mirror
    ``SqlFeatureSourceRepository.load_inputs`` exactly** — several registry
    features (``recency_days`` takes ``max()`` over every order; ``last_nps``
    ignores ``as_of`` entirely) do no filtering of their own and rely on the
    inputs already being cut. A mismatch here is a silent leakage bug, not a
    crash.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from retainx.domain.read_models import FeatureInputs


def normalize_cutoff(moment: datetime) -> datetime:
    """Truncate to UTC midnight — the stable key a rerun reproduces exactly."""
    return moment.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)


def build_cutoffs(start: datetime, end: datetime, stride_days: int) -> tuple[datetime, ...]:
    """Ascending UTC-midnight cutoffs from ``start`` to ``end`` inclusive.

    ``stride_days`` must be smaller than the churn horizon or churn dates fall
    between consecutive label windows and are never observed; the service
    enforces that. Returns empty when the range is inverted, which is how a
    caller detects "not enough history to back-date into".
    """
    if stride_days < 1:
        raise ValueError("stride_days must be >= 1")
    first, last = normalize_cutoff(start), normalize_cutoff(end)
    if first > last:
        return ()
    cutoffs: list[datetime] = []
    current = first
    while current <= last:
        cutoffs.append(current)
        current += timedelta(days=stride_days)
    return tuple(cutoffs)


def narrow_inputs(inputs: FeatureInputs, as_of: datetime) -> FeatureInputs:
    """Return ``inputs`` restricted to data strictly before ``as_of``.

    Mirrors ``load_inputs``: event *datetimes* compare against ``as_of``;
    payments and NPS compare their *dates* against ``as_of.date()``.
    """
    cutoff_date = as_of.astimezone(UTC).date()
    return FeatureInputs(
        customer_id=inputs.customer_id,
        signup_date=inputs.signup_date,
        contract_end_date=inputs.contract_end_date,
        mrr=inputs.mrr,
        plan=inputs.plan,
        transactions=tuple(row for row in inputs.transactions if row.occurred_at < as_of),
        usage=tuple(row for row in inputs.usage if row.occurred_at < as_of),
        tickets=tuple(row for row in inputs.tickets if row.opened_at < as_of),
        payments=tuple(row for row in inputs.payments if row.due_date < cutoff_date),
        nps=tuple(row for row in inputs.nps if row.responded_at < cutoff_date),
    )


def narrow_all(inputs: Sequence[FeatureInputs], as_of: datetime) -> list[FeatureInputs]:
    """``narrow_inputs`` across every customer for one cutoff."""
    return [narrow_inputs(item, as_of) for item in inputs]


def earliest_event(inputs: Sequence[FeatureInputs]) -> datetime | None:
    """Oldest event timestamp across all customers, or ``None`` when there is
    no event history at all.

    Derived from the already-loaded inputs rather than a separate ``MIN()``
    query, so bounding the grid costs nothing extra. Date-only sources
    (payments, NPS) are lifted to UTC midnight so all five streams compare.
    """
    oldest: datetime | None = None
    for item in inputs:
        candidates = [row.occurred_at for row in item.transactions]
        candidates += [row.occurred_at for row in item.usage]
        candidates += [row.opened_at for row in item.tickets]
        candidates += [
            datetime.combine(row.due_date, datetime.min.time(), tzinfo=UTC) for row in item.payments
        ]
        candidates += [
            datetime.combine(row.responded_at, datetime.min.time(), tzinfo=UTC) for row in item.nps
        ]
        for moment in candidates:
            if oldest is None or moment < oldest:
                oldest = moment
    return oldest
