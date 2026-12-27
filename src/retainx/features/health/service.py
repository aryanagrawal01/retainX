"""HealthService: run scoring, distribution, per-customer score and trend (FR-CH).

Health is computed from the latest feature snapshot per customer (M4), so the
engine reuses the feature registry rather than re-deriving anything from raw
data. A customer with no feature snapshot is skipped and reported.
"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from retainx.core.auth_context import AuthContext
from retainx.core.authz import AccessGuard, Permission
from retainx.core.exceptions import NotFoundError
from retainx.core.time import Clock
from retainx.domain.entities import HealthScore
from retainx.domain.interfaces.repositories import (
    CustomerRepository,
    FeatureSnapshotRepository,
    HealthScoreRepository,
    OrgSettingsRepository,
)
from retainx.domain.interfaces.uow import UnitOfWorkFactory
from retainx.features.audit.actions import AuditAction
from retainx.features.audit.service import AuditWriter
from retainx.features.health.engine import compute_health
from retainx.features.health.schemas import (
    HealthDistributionDTO,
    HealthPointDTO,
    HealthRunResultDTO,
    HealthScoreDTO,
)
from retainx.features.settings.config import resolve

DEFAULT_HISTORY_LIMIT = 30

SnapshotRepoFactory = Callable[[Session], FeatureSnapshotRepository]
ScoreRepoFactory = Callable[[Session], HealthScoreRepository]
SettingsRepoFactory = Callable[[Session], OrgSettingsRepository]
CustomerRepoFactory = Callable[[Session], CustomerRepository]


class HealthService:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        snapshots: SnapshotRepoFactory,
        scores: ScoreRepoFactory,
        settings: SettingsRepoFactory,
        customers: CustomerRepoFactory,
        audit: AuditWriter,
        guard: AccessGuard,
        clock: Clock,
    ) -> None:
        self._uow_factory = uow_factory
        self._snapshots = snapshots
        self._scores = scores
        self._settings = settings
        self._customers = customers
        self._audit = audit
        self._guard = guard
        self._clock = clock

    def run_scoring(self, ctx: AuthContext) -> HealthRunResultDTO:
        self._guard.require(ctx, Permission.HEALTH_COMPUTE)
        computed_at = self._clock.now()
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            config = resolve(self._settings(uow.session).get(ctx.org_id))
            latest = self._snapshots(uow.session).latest_per_customer(ctx.org_id)

            score_repo = self._scores(uow.session)
            for customer_id, features in latest:
                result = compute_health(features, config.health_weights, config.health_thresholds)
                score_repo.add(
                    HealthScore(
                        id=uuid4(),
                        org_id=ctx.org_id,
                        customer_id=customer_id,
                        computed_at=computed_at,
                        score=Decimal(str(result.score)),
                        band=result.band,
                        pillar_breakdown=result.pillar_breakdown,
                    )
                )

            total = sum(self._customers(uow.session).count_by_status(ctx.org_id).values())
            scored = len(latest)
            self._audit.record_in(
                uow.session,
                org_id=ctx.org_id,
                actor_id=ctx.user_id,
                action=AuditAction.HEALTH_COMPUTED,
                detail={"scored": scored, "without_features": max(total - scored, 0)},
            )
            uow.commit()
            return HealthRunResultDTO(
                customers_scored=scored,
                customers_without_features=max(total - scored, 0),
                computed_at=computed_at,
            )

    def get_distribution(self, ctx: AuthContext) -> HealthDistributionDTO:
        self._guard.require(ctx, Permission.HEALTH_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            repo = self._scores(uow.session)
            by_band = dict(repo.band_distribution(ctx.org_id))
            return HealthDistributionDTO(
                by_band=by_band,
                total=sum(by_band.values()),
                computed_at=repo.latest_computed_at(ctx.org_id),
            )

    def get_customer_health(self, ctx: AuthContext, customer_id: UUID) -> HealthScoreDTO:
        self._guard.require(ctx, Permission.HEALTH_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            if self._customers(uow.session).get(ctx.org_id, customer_id) is None:
                raise NotFoundError("Customer", str(customer_id))
            score = self._scores(uow.session).latest_for_customer(ctx.org_id, customer_id)
            if score is None:
                raise NotFoundError("HealthScore", str(customer_id))
            return HealthScoreDTO.from_entity(score)

    def get_history(
        self, ctx: AuthContext, customer_id: UUID, limit: int = DEFAULT_HISTORY_LIMIT
    ) -> list[HealthPointDTO]:
        self._guard.require(ctx, Permission.HEALTH_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            rows = self._scores(uow.session).history_for_customer(ctx.org_id, customer_id, limit)
            return [HealthPointDTO.from_entity(row) for row in rows]
