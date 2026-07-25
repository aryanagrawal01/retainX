"""RootCauseService: read-side root-cause explanations (FR-RCA).

The SHAP-style attribution, confidence, and reason codes are *computed* at
churn-scoring time (``churn/inference.py``, using :mod:`retainx.ml.explain`
and :mod:`retainx.features.root_cause.taxonomy`) and stored directly on each
``ChurnPrediction`` row. This service only reads and aggregates what is
already there — nothing about how scoring persists changes (ADR-0010).
"""

from __future__ import annotations

from collections.abc import Callable
from uuid import UUID

from sqlalchemy.orm import Session

from retainx.core.auth_context import AuthContext
from retainx.core.authz import AccessGuard, Permission
from retainx.core.exceptions import NotFoundError
from retainx.domain.entities import ChurnPrediction
from retainx.domain.enums import RiskBand
from retainx.domain.interfaces.repositories import ChurnPredictionRepository, CustomerRepository
from retainx.domain.interfaces.uow import UnitOfWorkFactory
from retainx.features.root_cause.schemas import (
    CustomerRootCauseDTO,
    DriverAggregateDTO,
    RootCauseDTO,
    ShapDriverDTO,
)
from retainx.features.root_cause.taxonomy import FEATURE_TO_REASON, REASON_LABELS

PredictionRepoFactory = Callable[[Session], ChurnPredictionRepository]
CustomerRepoFactory = Callable[[Session], CustomerRepository]

_MAX_DRIVERS = 6


class RootCauseService:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        predictions: PredictionRepoFactory,
        customers: CustomerRepoFactory,
        guard: AccessGuard,
    ) -> None:
        self._uow_factory = uow_factory
        self._predictions = predictions
        self._customers = customers
        self._guard = guard

    def get_customer_causes(
        self, ctx: AuthContext, customer_id: UUID
    ) -> CustomerRootCauseDTO | None:
        self._guard.require(ctx, Permission.PREDICTION_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            if self._customers(uow.session).get(ctx.org_id, customer_id) is None:
                raise NotFoundError("Customer", str(customer_id))
            prediction = self._predictions(uow.session).latest_for_customer(ctx.org_id, customer_id)
            if prediction is None:
                return None
            return root_cause_dto_from_prediction(prediction)

    def get_org_drivers(
        self, ctx: AuthContext, risk_band: RiskBand | None = None
    ) -> list[DriverAggregateDTO]:
        self._guard.require(ctx, Permission.PREDICTION_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            latest = self._predictions(uow.session).latest_per_customer(ctx.org_id)
            if risk_band is not None:
                latest = [p for p in latest if p.risk_band is risk_band]
            total = len(latest)
            counts: dict[str, int] = {}
            for prediction in latest:
                for code in set(prediction.reason_codes):
                    counts[code] = counts.get(code, 0) + 1
            aggregates = [
                DriverAggregateDTO(
                    reason_code=code,
                    label=REASON_LABELS.get(code, code),
                    customer_count=count,
                    share=round(count / total, 4) if total else 0.0,
                )
                for code, count in counts.items()
            ]
            aggregates.sort(key=lambda a: a.customer_count, reverse=True)
            return aggregates


def root_cause_dto_from_prediction(prediction: ChurnPrediction) -> CustomerRootCauseDTO:
    """Pure construction from an already-stored prediction row — shared by
    ``get_customer_causes`` and ``CustomerService.get_customer_360`` (M13),
    which needs the same reshaping without a second unit of work."""
    drivers = tuple(
        ShapDriverDTO(
            feature=str(d["feature"]),
            value=float(d["value"]) if d["value"] is not None else 0.0,
            contribution=float(d["shap"]),
        )
        for d in prediction.shap_values[:_MAX_DRIVERS]
    )
    causes = tuple(_cause_dto(code, drivers) for code in prediction.reason_codes)
    return CustomerRootCauseDTO(
        customer_id=prediction.customer_id,
        predicted_at=prediction.predicted_at,
        probability=float(prediction.probability),
        confidence=float(prediction.confidence),
        causes=causes,
        drivers=drivers,
    )


def _cause_dto(code: str, drivers: tuple[ShapDriverDTO, ...]) -> RootCauseDTO:
    """The strongest driver whose feature maps to ``code`` (drivers are
    already ranked by absolute contribution, so the first match wins)."""
    driver = next((d for d in drivers if FEATURE_TO_REASON.get(d.feature) == code), None)
    return RootCauseDTO(
        reason_code=code,
        label=REASON_LABELS.get(code, code),
        top_feature=driver.feature if driver is not None else "",
        contribution=driver.contribution if driver is not None else 0.0,
    )
