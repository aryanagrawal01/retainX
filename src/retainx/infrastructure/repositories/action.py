"""Action-layer repositories: catalog, rules, recommendations, effectiveness."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from retainx.domain.entities import (
    ActionCatalog,
    ActionEffectiveness,
    BusinessRule,
    Recommendation,
)
from retainx.domain.enums import RecommendationStatus
from retainx.features.recommendations.scoring import bayesian_success_rate
from retainx.infrastructure.repositories.base import OrgScopedRepository


class SqlActionCatalogRepository(OrgScopedRepository[ActionCatalog]):
    def __init__(self, session: Session) -> None:
        super().__init__(session, ActionCatalog)

    def add(self, action: ActionCatalog) -> None:
        self._session.add(action)

    def get(self, org_id: UUID, action_id: UUID) -> ActionCatalog | None:
        return self._session.execute(
            self._scoped(org_id).where(ActionCatalog.id == action_id)
        ).scalar_one_or_none()

    def get_by_code(self, org_id: UUID, code: str) -> ActionCatalog | None:
        return self._session.execute(
            self._scoped(org_id).where(ActionCatalog.code == code)
        ).scalar_one_or_none()

    def list_active(self, org_id: UUID) -> list[ActionCatalog]:
        rows = (
            self._session.execute(
                self._scoped(org_id)
                .where(ActionCatalog.is_active.is_(True))
                .order_by(ActionCatalog.name.asc())
            )
            .scalars()
            .all()
        )
        return list(rows)

    def has_any(self, org_id: UUID) -> bool:
        return self._session.execute(self._scoped(org_id).limit(1)).scalar_one_or_none() is not None


class SqlBusinessRuleRepository(OrgScopedRepository[BusinessRule]):
    def __init__(self, session: Session) -> None:
        super().__init__(session, BusinessRule)

    def add(self, rule: BusinessRule) -> None:
        self._session.add(rule)

    def get(self, org_id: UUID, rule_id: UUID) -> BusinessRule | None:
        return self._session.execute(
            self._scoped(org_id).where(BusinessRule.id == rule_id)
        ).scalar_one_or_none()

    def list_all(self, org_id: UUID) -> list[BusinessRule]:
        rows = (
            self._session.execute(self._scoped(org_id).order_by(BusinessRule.priority.asc()))
            .scalars()
            .all()
        )
        return list(rows)

    def list_active_ordered(self, org_id: UUID) -> list[BusinessRule]:
        rows = (
            self._session.execute(
                self._scoped(org_id)
                .where(BusinessRule.is_active.is_(True))
                .order_by(BusinessRule.priority.asc())
            )
            .scalars()
            .all()
        )
        return list(rows)

    def update(
        self,
        org_id: UUID,
        rule_id: UUID,
        *,
        name: str,
        priority: int,
        conditions: list[dict[str, Any]],
        effect_params: dict[str, Any],
    ) -> None:
        rule = self.get(org_id, rule_id)
        if rule is not None:
            rule.name = name
            rule.priority = priority
            rule.conditions = conditions
            rule.effect_params = effect_params

    def set_active(self, org_id: UUID, rule_id: UUID, is_active: bool) -> None:
        rule = self.get(org_id, rule_id)
        if rule is not None:
            rule.is_active = is_active

    def delete(self, org_id: UUID, rule_id: UUID) -> None:
        rule = self.get(org_id, rule_id)
        if rule is not None:
            self._session.delete(rule)

    def has_any(self, org_id: UUID) -> bool:
        return self._session.execute(self._scoped(org_id).limit(1)).scalar_one_or_none() is not None


class SqlRecommendationRepository(OrgScopedRepository[Recommendation]):
    def __init__(self, session: Session) -> None:
        super().__init__(session, Recommendation)

    def add_batch(self, recommendations: Sequence[Recommendation]) -> None:
        self._session.add_all(recommendations)

    def get(self, org_id: UUID, recommendation_id: UUID) -> Recommendation | None:
        return self._session.execute(
            self._scoped(org_id).where(Recommendation.id == recommendation_id)
        ).scalar_one_or_none()

    def latest_for_customer(self, org_id: UUID, customer_id: UUID) -> list[Recommendation]:
        # The most recent generation batch = the max generated_at for this
        # customer; return only that batch's rows, ranked ascending.
        latest_at = self._session.execute(
            select(Recommendation.generated_at)
            .where(Recommendation.org_id == org_id, Recommendation.customer_id == customer_id)
            .order_by(Recommendation.generated_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        if latest_at is None:
            return []
        rows = (
            self._session.execute(
                self._scoped(org_id)
                .where(
                    Recommendation.customer_id == customer_id,
                    Recommendation.generated_at == latest_at,
                )
                .order_by(Recommendation.rank.asc())
            )
            .scalars()
            .all()
        )
        return list(rows)

    def supersede_proposed_for_customer(self, org_id: UUID, customer_id: UUID) -> int:
        result = self._session.execute(
            update(Recommendation)
            .where(
                Recommendation.org_id == org_id,
                Recommendation.customer_id == customer_id,
                Recommendation.status == RecommendationStatus.PROPOSED,
            )
            .values(status=RecommendationStatus.SUPERSEDED)
        )
        return result.rowcount

    def update_status(
        self, org_id: UUID, recommendation_id: UUID, status: RecommendationStatus
    ) -> None:
        recommendation = self.get(org_id, recommendation_id)
        if recommendation is not None:
            recommendation.status = status


class SqlActionEffectivenessRepository(OrgScopedRepository[ActionEffectiveness]):
    def __init__(self, session: Session) -> None:
        super().__init__(session, ActionEffectiveness)

    def get(
        self,
        org_id: UUID,
        action_id: UUID,
        segment_scheme: str | None,
        segment_name: str | None,
        risk_band: str | None,
    ) -> ActionEffectiveness | None:
        return self._session.execute(
            self._scoped(org_id).where(
                ActionEffectiveness.action_id == action_id,
                ActionEffectiveness.segment_scheme == segment_scheme,
                ActionEffectiveness.segment_name == segment_name,
                ActionEffectiveness.risk_band == risk_band,
            )
        ).scalar_one_or_none()

    def list_for_action(self, org_id: UUID, action_id: UUID) -> list[ActionEffectiveness]:
        rows = (
            self._session.execute(
                self._scoped(org_id).where(ActionEffectiveness.action_id == action_id)
            )
            .scalars()
            .all()
        )
        return list(rows)

    def record_outcome(
        self,
        org_id: UUID,
        action_id: UUID,
        segment_scheme: str | None,
        segment_name: str | None,
        risk_band: str | None,
        *,
        retained: bool,
        prior_mean: float,
        now: datetime,
    ) -> ActionEffectiveness:
        row = self.get(org_id, action_id, segment_scheme, segment_name, risk_band)
        if row is None:
            row = ActionEffectiveness(
                id=uuid4(),
                org_id=org_id,
                action_id=action_id,
                segment_scheme=segment_scheme,
                segment_name=segment_name,
                risk_band=risk_band,
                attempts=0,
                successes=0,
                success_rate=None,
                last_updated_at=now,
            )
            self._session.add(row)
        row.attempts += 1
        if retained:
            row.successes += 1
        row.success_rate = Decimal(
            str(round(bayesian_success_rate(row.attempts, row.successes, prior_mean), 5))
        )
        row.last_updated_at = now
        return row
