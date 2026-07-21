"""SettingsService: view and edit org analytics configuration (FR-SET-01, FR-CH-02)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from uuid import uuid4

from sqlalchemy.orm import Session

from retainx.core.auth_context import AuthContext
from retainx.core.authz import AccessGuard, Permission
from retainx.core.exceptions import ValidationError
from retainx.domain.entities import OrgSettings
from retainx.domain.enums import HealthBand, HealthPillar
from retainx.domain.interfaces.repositories import OrgSettingsRepository
from retainx.domain.interfaces.uow import UnitOfWorkFactory
from retainx.features.audit.actions import AuditAction
from retainx.features.audit.service import AuditWriter
from retainx.features.health.defaults import (
    DEFAULT_OBSERVATION_WINDOW_DAYS,
    DEFAULT_THRESHOLDS,
    DEFAULT_WEIGHTS,
)
from retainx.features.settings.config import resolve
from retainx.features.settings.schemas import OrgSettingsDTO, UpdateHealthSettingsRequest

SettingsRepoFactory = Callable[[Session], OrgSettingsRepository]

_VALID_PILLARS = frozenset(p.value for p in HealthPillar)
_THRESHOLD_KEYS = (HealthBand.HEALTHY.value, HealthBand.WARNING.value, HealthBand.HIGH_RISK.value)
_SCORE_MIN = 0.0
_SCORE_MAX = 100.0


class SettingsService:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        settings: SettingsRepoFactory,
        audit: AuditWriter,
        guard: AccessGuard,
    ) -> None:
        self._uow_factory = uow_factory
        self._settings = settings
        self._audit = audit
        self._guard = guard

    def get_settings(self, ctx: AuthContext) -> OrgSettingsDTO:
        self._guard.require(ctx, Permission.SETTINGS_VIEW)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            return OrgSettingsDTO.from_resolved(
                resolve(self._settings(uow.session).get(ctx.org_id))
            )

    def update_health_settings(
        self, ctx: AuthContext, req: UpdateHealthSettingsRequest
    ) -> OrgSettingsDTO:
        self._guard.require(ctx, Permission.SETTINGS_MANAGE)
        if req.health_weights is not None:
            _validate_weights(req.health_weights)
        if req.health_thresholds is not None:
            _validate_thresholds(req.health_thresholds)

        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            repo = self._settings(uow.session)
            entity = repo.get(ctx.org_id)
            if entity is None:
                entity = OrgSettings(
                    id=uuid4(),
                    org_id=ctx.org_id,
                    health_weights=dict(DEFAULT_WEIGHTS),
                    health_thresholds=dict(DEFAULT_THRESHOLDS),
                    observation_window_days=DEFAULT_OBSERVATION_WINDOW_DAYS,
                )
                repo.add(entity)

            changed: list[str] = []
            if req.health_weights is not None:
                entity.health_weights = {k: float(v) for k, v in req.health_weights.items()}
                changed.append("health_weights")
            if req.health_thresholds is not None:
                entity.health_thresholds = {k: float(v) for k, v in req.health_thresholds.items()}
                changed.append("health_thresholds")
            if req.observation_window_days is not None:
                entity.observation_window_days = req.observation_window_days
                changed.append("observation_window_days")

            if not changed:
                raise ValidationError("Nothing to update")

            self._audit.record_in(
                uow.session,
                org_id=ctx.org_id,
                actor_id=ctx.user_id,
                action=AuditAction.SETTINGS_UPDATED,
                entity_type="org_settings",
                entity_id=entity.id,
                detail={"fields": changed},
            )
            uow.commit()
            return OrgSettingsDTO.from_resolved(resolve(entity))


def _validate_weights(weights: Mapping[str, float]) -> None:
    if not weights:
        raise ValidationError("health_weights cannot be empty")
    unknown = set(weights) - _VALID_PILLARS
    if unknown:
        raise ValidationError(f"Unknown health pillars: {', '.join(sorted(unknown))}")
    if any(value < 0 for value in weights.values()):
        raise ValidationError("Pillar weights must be non-negative")
    if sum(weights.values()) <= 0:
        raise ValidationError("At least one pillar weight must be positive")


def _validate_thresholds(thresholds: Mapping[str, float]) -> None:
    unknown = set(thresholds) - set(_THRESHOLD_KEYS)
    if unknown:
        raise ValidationError(f"Unknown health bands: {', '.join(sorted(unknown))}")
    merged = {**DEFAULT_THRESHOLDS, **thresholds}
    healthy = merged[HealthBand.HEALTHY.value]
    warning = merged[HealthBand.WARNING.value]
    high_risk = merged[HealthBand.HIGH_RISK.value]
    if not all(_SCORE_MIN <= v <= _SCORE_MAX for v in (healthy, warning, high_risk)):
        raise ValidationError("Band thresholds must be between 0 and 100")
    if not (healthy > warning > high_risk):
        raise ValidationError("Thresholds must satisfy healthy > warning > high_risk")
