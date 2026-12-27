"""FeatureEngineeringService: compute and store versioned feature snapshots.

Implements FR-FE: deterministic, as-of computation from the single registry,
stored as immutable versioned snapshots. A run computes every fs_v1 feature for
every customer as of a single cutoff (default: now) and inserts one snapshot
row per customer.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from retainx.core.auth_context import AuthContext
from retainx.core.authz import AccessGuard, Permission
from retainx.core.exceptions import InsufficientDataError, NotFoundError
from retainx.core.time import Clock
from retainx.domain.entities import FeatureSnapshot
from retainx.domain.interfaces.repositories import (
    CustomerRepository,
    FeatureSnapshotRepository,
    FeatureSourceRepository,
)
from retainx.domain.interfaces.uow import UnitOfWorkFactory
from retainx.features.audit.actions import AuditAction
from retainx.features.audit.service import AuditWriter
from retainx.features.feature_engineering.backfill import (
    build_cutoffs,
    earliest_event,
    narrow_inputs,
    normalize_cutoff,
)
from retainx.features.feature_engineering.registry import (
    FEATURE_SET_VERSION,
    REGISTRY,
    compute_all,
)
from retainx.features.feature_engineering.schemas import (
    BackfillCutoffResultDTO,
    BackfillResultDTO,
    CustomerFeaturesDTO,
    FeatureDefinitionDTO,
    FeatureRunResultDTO,
)

# Defaults mirror the churn trainer: DEFAULT_HORIZON_DAYS matches the model's
# default label window, and the stride is deliberately smaller so consecutive
# windows overlap and no churn date can fall between them.
DEFAULT_HORIZON_DAYS = 90
DEFAULT_STRIDE_DAYS = 30
DEFAULT_LOOKBACK_DAYS = 730  # 24 months, clamped to the data actually present

SourceRepoFactory = Callable[[Session], FeatureSourceRepository]
SnapshotRepoFactory = Callable[[Session], FeatureSnapshotRepository]
CustomerRepoFactory = Callable[[Session], CustomerRepository]


class FeatureEngineeringService:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        source: SourceRepoFactory,
        snapshots: SnapshotRepoFactory,
        customers: CustomerRepoFactory,
        audit: AuditWriter,
        guard: AccessGuard,
        clock: Clock,
    ) -> None:
        self._uow_factory = uow_factory
        self._source = source
        self._snapshots = snapshots
        self._customers = customers
        self._audit = audit
        self._guard = guard
        self._clock = clock

    def list_definitions(self, ctx: AuthContext) -> list[FeatureDefinitionDTO]:
        self._guard.require(ctx, Permission.FEATURE_VIEW)
        return [FeatureDefinitionDTO.from_definition(d) for d in REGISTRY]

    def compute_features(
        self, ctx: AuthContext, as_of: datetime | None = None
    ) -> FeatureRunResultDTO:
        """Compute fs_v1 for every customer and store one snapshot each.

        ``as_of`` defaults to now; passing an earlier cutoff computes features
        as they would have looked then (used by as-of training-set assembly in
        M7). Only data strictly before the cutoff is used (leakage guard).
        """
        self._guard.require(ctx, Permission.FEATURE_COMPUTE)
        cutoff = as_of if as_of is not None else self._clock.now()
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            inputs = self._source(uow.session).load_inputs(ctx.org_id, cutoff)
            snapshots = self._snapshots(uow.session)
            for customer_inputs in inputs:
                snapshots.add(
                    FeatureSnapshot(
                        id=uuid4(),
                        org_id=ctx.org_id,
                        customer_id=customer_inputs.customer_id,
                        feature_set_version=FEATURE_SET_VERSION,
                        computed_at=cutoff,
                        features=compute_all(customer_inputs, cutoff),
                    )
                )
            self._audit.record_in(
                uow.session,
                org_id=ctx.org_id,
                actor_id=ctx.user_id,
                action=AuditAction.FEATURES_COMPUTED,
                detail={
                    "customers": len(inputs),
                    "feature_set_version": FEATURE_SET_VERSION,
                    "as_of": cutoff.isoformat(),
                },
            )
            uow.commit()
            return FeatureRunResultDTO(
                customers_processed=len(inputs),
                feature_set_version=FEATURE_SET_VERSION,
                computed_at=cutoff,
            )

    def backfill_training_snapshots(
        self,
        ctx: AuthContext,
        horizon_days: int = DEFAULT_HORIZON_DAYS,
        stride_days: int = DEFAULT_STRIDE_DAYS,
        lookback_days: int = DEFAULT_LOOKBACK_DAYS,
    ) -> BackfillResultDTO:
        """Write feature snapshots on a fixed historical calendar grid.

        ``compute_features`` stamps every snapshot at "now", whose label window
        has not elapsed, so the churn trainer censors all of it (0 rows, 0
        positives). This walks a grid of past cutoffs whose windows *have*
        elapsed, computing each customer's features as they stood then.

        The grid is identical for every customer regardless of outcome — a
        churn-aware grid would position positive rows at a fixed offset from
        the churn event and teach the model that artefact instead of the
        signal.

        Cost: ``load_inputs`` is six full table scans, so it runs **once** at
        the newest cutoff and ``narrow_inputs`` re-cuts in memory per cutoff.
        Each cutoff commits separately, so a long run is resumable and holds no
        long transaction.
        """
        self._guard.require(ctx, Permission.FEATURE_COMPUTE)
        if stride_days >= horizon_days:
            raise ValueError(
                f"stride_days ({stride_days}) must be < horizon_days ({horizon_days}) "
                "or churn dates fall between consecutive label windows"
            )

        # A cutoff newer than this has an unelapsed window; the trainer would
        # censor every row it produced, so computing them is pure waste.
        newest = normalize_cutoff(self._clock.now() - timedelta(days=horizon_days))

        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            inputs = self._source(uow.session).load_inputs(ctx.org_id, newest)
            oldest_event = earliest_event(inputs)

        if not inputs:
            raise InsufficientDataError("no customers to backfill; import customer data first")
        if oldest_event is None:
            raise InsufficientDataError(
                "no event history before "
                f"{newest.date()}; import transactions/usage/tickets covering at least "
                f"{horizon_days} days of the past before backfilling"
            )

        oldest = max(normalize_cutoff(oldest_event), newest - timedelta(days=lookback_days))
        cutoffs = build_cutoffs(oldest, newest, stride_days)
        if not cutoffs:
            raise InsufficientDataError(
                f"history spans {(newest - oldest_event).days} day(s) before "
                f"{newest.date()}; need at least one cutoff with a fully elapsed "
                f"{horizon_days}-day label window"
            )

        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            existing = self._snapshots(uow.session).existing_keys(
                ctx.org_id, FEATURE_SET_VERSION, cutoffs
            )

        per_cutoff: list[BackfillCutoffResultDTO] = []
        for cutoff in cutoffs:
            # One transaction per cutoff: resumable, and no long-held locks.
            with self._uow_factory() as uow:
                uow.bind_org(ctx.org_id)
                snapshots = self._snapshots(uow.session)
                written = skipped = 0
                for customer_inputs in inputs:
                    if (customer_inputs.customer_id, cutoff) in existing:
                        skipped += 1
                        continue
                    narrowed = narrow_inputs(customer_inputs, cutoff)
                    snapshots.add(
                        FeatureSnapshot(
                            id=uuid4(),
                            org_id=ctx.org_id,
                            customer_id=narrowed.customer_id,
                            feature_set_version=FEATURE_SET_VERSION,
                            computed_at=cutoff,
                            features=compute_all(narrowed, cutoff),
                        )
                    )
                    written += 1
                uow.commit()
            per_cutoff.append(
                BackfillCutoffResultDTO(
                    cutoff=cutoff, snapshots_written=written, snapshots_skipped=skipped
                )
            )

        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            self._audit.record_in(
                uow.session,
                org_id=ctx.org_id,
                actor_id=ctx.user_id,
                action=AuditAction.FEATURES_COMPUTED,
                detail={
                    "mode": "historical_backfill",
                    "feature_set_version": FEATURE_SET_VERSION,
                    "horizon_days": horizon_days,
                    "stride_days": stride_days,
                    "cutoffs": len(cutoffs),
                    "oldest_cutoff": cutoffs[0].isoformat(),
                    "newest_cutoff": cutoffs[-1].isoformat(),
                    "snapshots_written": sum(c.snapshots_written for c in per_cutoff),
                },
            )
            uow.commit()

        return BackfillResultDTO(
            feature_set_version=FEATURE_SET_VERSION,
            horizon_days=horizon_days,
            stride_days=stride_days,
            cutoffs=tuple(per_cutoff),
            snapshots_written=sum(c.snapshots_written for c in per_cutoff),
            snapshots_skipped=sum(c.snapshots_skipped for c in per_cutoff),
        )

    def get_customer_features(self, ctx: AuthContext, customer_id: UUID) -> CustomerFeaturesDTO:
        self._guard.require(ctx, Permission.FEATURE_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            if self._customers(uow.session).get(ctx.org_id, customer_id) is None:
                raise NotFoundError("Customer", str(customer_id))
            snapshot = self._snapshots(uow.session).latest_for_customer(ctx.org_id, customer_id)
            if snapshot is None:
                raise NotFoundError("FeatureSnapshot", str(customer_id))
            return CustomerFeaturesDTO.from_entity(snapshot)

    def latest_run_at(self, ctx: AuthContext) -> datetime | None:
        self._guard.require(ctx, Permission.FEATURE_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            return self._snapshots(uow.session).latest_computed_at(ctx.org_id)
