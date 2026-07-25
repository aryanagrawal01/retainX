"""RevenueRiskService: MRR/ARR at risk, dimensional breakdowns, trend history,
and the dollar-ranked at-risk queue (FR-RAR).

Revenue at risk = sum(customer.mrr * latest churn probability) over every
customer with a churn prediction (ARCHITECTURE.md section §9.4/FR-RAR-01).
Customers with no churn prediction yet are excluded — like CLV, this service
reads churn's output rather than duplicating it.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from retainx.core.auth_context import AuthContext
from retainx.core.authz import AccessGuard, Permission
from retainx.core.time import Clock
from retainx.domain.entities import RevenueRiskSnapshot
from retainx.domain.enums import NotificationType, RiskBand, Role, SegmentScheme
from retainx.domain.interfaces.repositories import (
    ChurnPredictionRepository,
    CustomerRepository,
    RevenueRiskSnapshotRepository,
    SegmentMembershipRepository,
    UserRepository,
)
from retainx.domain.interfaces.uow import UnitOfWorkFactory
from retainx.features.audit.actions import AuditAction
from retainx.features.audit.service import AuditWriter
from retainx.features.notifications.service import (
    NotificationRepoFactory,
    NotificationWriter,
    recipients_with_roles,
)
from retainx.features.revenue_risk.schemas import AtRiskDollarDTO, RevenueRiskDTO

ChurnPredictionRepoFactory = Callable[[Session], ChurnPredictionRepository]
CustomerRepoFactory = Callable[[Session], CustomerRepository]
SegmentMembershipRepoFactory = Callable[[Session], SegmentMembershipRepository]
SnapshotRepoFactory = Callable[[Session], RevenueRiskSnapshotRepository]
UserRepoFactory = Callable[[Session], UserRepository]

_DEFAULT_AT_RISK_LIMIT = 20
_UNKNOWN = "Unknown"
_UNSEGMENTED = "Unsegmented"
_CRITICAL_RISK_RECIPIENT_ROLES = (Role.ADMIN, Role.EXECUTIVE)


class RevenueRiskService:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        churn_predictions: ChurnPredictionRepoFactory,
        customers: CustomerRepoFactory,
        memberships: SegmentMembershipRepoFactory,
        snapshots: SnapshotRepoFactory,
        users: UserRepoFactory,
        notifications: NotificationRepoFactory,
        notifier: NotificationWriter,
        audit: AuditWriter,
        guard: AccessGuard,
        clock: Clock,
    ) -> None:
        self._uow_factory = uow_factory
        self._churn_predictions = churn_predictions
        self._customers = customers
        self._memberships = memberships
        self._snapshots = snapshots
        self._users = users
        self._notifications = notifications
        self._notifier = notifier
        self._audit = audit
        self._guard = guard
        self._clock = clock

    def compute_snapshot(self, ctx: AuthContext) -> RevenueRiskDTO:
        self._guard.require(ctx, Permission.REVENUE_RISK_RUN)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            mrr_at_risk, breakdown, critical_count = self._compute(ctx.org_id, uow.session)
            now = self._clock.now()
            snapshot = RevenueRiskSnapshot(
                id=uuid4(),
                org_id=ctx.org_id,
                computed_at=now,
                mrr_at_risk=_money(mrr_at_risk),
                arr_at_risk=_money(mrr_at_risk * 12),
                breakdown=breakdown,
            )
            self._snapshots(uow.session).add(snapshot)
            self._audit.record_in(
                uow.session,
                org_id=ctx.org_id,
                actor_id=ctx.user_id,
                action=AuditAction.REVENUE_RISK_COMPUTED,
                detail={"mrr_at_risk": float(_money(mrr_at_risk))},
            )
            if critical_count > 0:
                recipients = recipients_with_roles(
                    self._users(uow.session), ctx.org_id, _CRITICAL_RISK_RECIPIENT_ROLES
                )
                for recipient_id in recipients:
                    self._notifier.emit_in(
                        uow.session,
                        self._notifications,
                        org_id=ctx.org_id,
                        user_id=recipient_id,
                        notif_type=NotificationType.CRITICAL_RISK_CUSTOMERS,
                        title=f"{critical_count} customer(s) now at critical risk",
                        body=(
                            f"The latest revenue-at-risk snapshot found {critical_count} "
                            "customer(s) in the critical risk band."
                        ),
                    )
            dto = RevenueRiskDTO.from_entity(snapshot)
            uow.commit()
            return dto

    def get_latest(self, ctx: AuthContext) -> RevenueRiskDTO | None:
        self._guard.require(ctx, Permission.REVENUE_RISK_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            snapshot = self._snapshots(uow.session).latest(ctx.org_id)
            return RevenueRiskDTO.from_entity(snapshot) if snapshot is not None else None

    def get_trend(self, ctx: AuthContext, window_days: int) -> list[RevenueRiskDTO]:
        self._guard.require(ctx, Permission.REVENUE_RISK_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            since = self._clock.now() - timedelta(days=window_days)
            rows = self._snapshots(uow.session).trend(ctx.org_id, since)
            return [RevenueRiskDTO.from_entity(row) for row in rows]

    def get_breakdown(self, ctx: AuthContext, dimension: str) -> dict[str, float]:
        self._guard.require(ctx, Permission.REVENUE_RISK_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            snapshot = self._snapshots(uow.session).latest(ctx.org_id)
            if snapshot is None:
                return {}
            return dict(snapshot.breakdown.get(dimension, {}))

    def get_at_risk_queue(
        self, ctx: AuthContext, limit: int = _DEFAULT_AT_RISK_LIMIT
    ) -> list[AtRiskDollarDTO]:
        self._guard.require(ctx, Permission.REVENUE_RISK_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            predictions = self._churn_predictions(uow.session).latest_per_customer(ctx.org_id)
            customers = self._customers(uow.session)
            rows: list[AtRiskDollarDTO] = []
            for prediction in predictions:
                customer = customers.get(ctx.org_id, prediction.customer_id)
                if customer is None:
                    continue
                rows.append(
                    AtRiskDollarDTO(
                        customer_id=customer.id,
                        external_customer_id=customer.external_customer_id,
                        name=customer.name,
                        mrr=float(customer.mrr),
                        probability=float(prediction.probability),
                        mrr_at_risk=float(_money(customer.mrr * prediction.probability)),
                        risk_band=prediction.risk_band,
                    )
                )
            rows.sort(key=lambda r: r.mrr_at_risk, reverse=True)
            return rows[:limit]

    # --- Internals -----------------------------------------------------------

    def _compute(
        self, org_id: UUID, session: Session
    ) -> tuple[Decimal, dict[str, dict[str, float]], int]:
        predictions = self._churn_predictions(session).latest_per_customer(org_id)
        customers = self._customers(session)
        segment_map = self._memberships(session).customer_segment_map(org_id, SegmentScheme.RFM)

        by_region: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
        by_product: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
        by_segment: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
        by_band: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
        total = Decimal("0")
        critical_count = 0

        for prediction in predictions:
            customer = customers.get(org_id, prediction.customer_id)
            if customer is None:
                continue
            at_risk = customer.mrr * prediction.probability
            total += at_risk
            by_region[customer.region or _UNKNOWN] += at_risk
            by_product[customer.product or _UNKNOWN] += at_risk
            by_segment[segment_map.get(customer.id, _UNSEGMENTED)] += at_risk
            by_band[prediction.risk_band.value] += at_risk
            if prediction.risk_band is RiskBand.CRITICAL:
                critical_count += 1

        breakdown = {
            "region": _floatify(by_region),
            "product": _floatify(by_product),
            "segment": _floatify(by_segment),
            "band": _floatify(by_band),
        }
        return total, breakdown, critical_count


def _money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"))


def _floatify(values: dict[str, Decimal]) -> dict[str, float]:
    return {key: float(_money(value)) for key, value in values.items()}
