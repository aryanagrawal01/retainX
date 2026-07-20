"""FeatureEngineeringService: compute and store versioned feature snapshots.

Implements FR-FE: deterministic, as-of computation from the single registry,
stored as immutable versioned snapshots. A run computes every fs_v1 feature for
every customer as of a single cutoff (default: now) and inserts one snapshot
row per customer.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from retainx.core.auth_context import AuthContext
from retainx.core.authz import AccessGuard, Permission
from retainx.core.exceptions import NotFoundError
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
from retainx.features.feature_engineering.registry import (
    FEATURE_SET_VERSION,
    REGISTRY,
    compute_all,
)
from retainx.features.feature_engineering.schemas import (
    CustomerFeaturesDTO,
    FeatureDefinitionDTO,
    FeatureRunResultDTO,
)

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
