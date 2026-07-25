"""In-memory fakes for the M10 action-layer repositories."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from retainx.domain.entities import ActionCatalog, ActionEffectiveness, BusinessRule, Recommendation
from retainx.domain.enums import RecommendationStatus
from retainx.features.recommendations.scoring import bayesian_success_rate


class InMemoryActionCatalogRepository:
    def __init__(self) -> None:
        self.rows: dict[UUID, ActionCatalog] = {}

    def add(self, action: ActionCatalog) -> None:
        self.rows[action.id] = action

    def get(self, org_id: UUID, action_id: UUID) -> ActionCatalog | None:
        action = self.rows.get(action_id)
        return action if action is not None and action.org_id == org_id else None

    def get_by_code(self, org_id: UUID, code: str) -> ActionCatalog | None:
        return next((a for a in self.rows.values() if a.org_id == org_id and a.code == code), None)

    def list_active(self, org_id: UUID) -> list[ActionCatalog]:
        items = [a for a in self.rows.values() if a.org_id == org_id and a.is_active]
        items.sort(key=lambda a: a.name)
        return items

    def has_any(self, org_id: UUID) -> bool:
        return any(a.org_id == org_id for a in self.rows.values())


class InMemoryBusinessRuleRepository:
    def __init__(self) -> None:
        self.rows: dict[UUID, BusinessRule] = {}

    def add(self, rule: BusinessRule) -> None:
        self.rows[rule.id] = rule

    def get(self, org_id: UUID, rule_id: UUID) -> BusinessRule | None:
        rule = self.rows.get(rule_id)
        return rule if rule is not None and rule.org_id == org_id else None

    def list_all(self, org_id: UUID) -> list[BusinessRule]:
        items = [r for r in self.rows.values() if r.org_id == org_id]
        items.sort(key=lambda r: r.priority)
        return items

    def list_active_ordered(self, org_id: UUID) -> list[BusinessRule]:
        items = [r for r in self.rows.values() if r.org_id == org_id and r.is_active]
        items.sort(key=lambda r: r.priority)
        return items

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
            del self.rows[rule_id]

    def has_any(self, org_id: UUID) -> bool:
        return any(r.org_id == org_id for r in self.rows.values())


class InMemoryRecommendationRepository:
    def __init__(self) -> None:
        self.rows: list[Recommendation] = []

    def add_batch(self, recommendations: list[Recommendation]) -> None:
        self.rows.extend(recommendations)

    def get(self, org_id: UUID, recommendation_id: UUID) -> Recommendation | None:
        return next(
            (r for r in self.rows if r.org_id == org_id and r.id == recommendation_id),
            None,
        )

    def latest_for_customer(self, org_id: UUID, customer_id: UUID) -> list[Recommendation]:
        matches = [r for r in self.rows if r.org_id == org_id and r.customer_id == customer_id]
        if not matches:
            return []
        latest_at = max(r.generated_at for r in matches)
        latest = [r for r in matches if r.generated_at == latest_at]
        latest.sort(key=lambda r: r.rank)
        return latest

    def supersede_proposed_for_customer(self, org_id: UUID, customer_id: UUID) -> int:
        count = 0
        for r in self.rows:
            if (
                r.org_id == org_id
                and r.customer_id == customer_id
                and r.status is RecommendationStatus.PROPOSED
            ):
                r.status = RecommendationStatus.SUPERSEDED
                count += 1
        return count

    def update_status(
        self, org_id: UUID, recommendation_id: UUID, status: RecommendationStatus
    ) -> None:
        rec = self.get(org_id, recommendation_id)
        if rec is not None:
            rec.status = status


class InMemoryActionEffectivenessRepository:
    def __init__(self) -> None:
        self.rows: list[ActionEffectiveness] = []

    def get(
        self,
        org_id: UUID,
        action_id: UUID,
        segment_scheme: str | None,
        segment_name: str | None,
        risk_band: str | None,
    ) -> ActionEffectiveness | None:
        return next(
            (
                e
                for e in self.rows
                if e.org_id == org_id
                and e.action_id == action_id
                and e.segment_scheme == segment_scheme
                and e.segment_name == segment_name
                and e.risk_band == risk_band
            ),
            None,
        )

    def list_for_action(self, org_id: UUID, action_id: UUID) -> list[ActionEffectiveness]:
        return [e for e in self.rows if e.org_id == org_id and e.action_id == action_id]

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
            self.rows.append(row)
        row.attempts += 1
        if retained:
            row.successes += 1
        row.success_rate = Decimal(
            str(round(bayesian_success_rate(row.attempts, row.successes, prior_mean), 5))
        )
        row.last_updated_at = now
        return row
