"""Deterministic business-rule evaluation (FR-BRE-01/03, ARCHITECTURE.md
section 16.1 step 3).

Pure functions decoupled from the ORM: ``RuleDef`` is a rule in its
evaluatable form, ``RecommendationCandidate`` is the (customer, action) pair
a rule conditions on. No I/O, no randomness — the same rules and candidate
always produce the same result.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from retainx.domain.enums import RuleEffect

_SUPPORTED_OPS = ("eq", "in")


@dataclass(frozen=True)
class RecommendationCandidate:
    """The fields business rules can condition on for one (customer, action)
    pairing — deliberately small; extend as new condition fields are needed."""

    action_code: str
    value_tier: str | None
    risk_band: str


@dataclass(frozen=True)
class RuleDef:
    """A business rule in its pure, evaluatable form."""

    id: UUID
    name: str
    priority: int
    conditions: tuple[dict[str, Any], ...]
    effect: RuleEffect
    effect_params: dict[str, Any]


@dataclass(frozen=True)
class AppliedRule:
    rule_id: UUID
    name: str
    effect: RuleEffect
    params: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": str(self.rule_id),
            "name": self.name,
            "effect": self.effect.value,
            "params": self.params,
        }


@dataclass(frozen=True)
class RuleEvaluationResult:
    blocked: bool
    requires_approval: bool
    escalated: bool
    applied: tuple[AppliedRule, ...]


def _matches(condition: dict[str, Any], candidate: RecommendationCandidate) -> bool:
    field, op, value = condition["field"], condition["op"], condition["value"]
    if op not in _SUPPORTED_OPS:
        raise ValueError(f"unsupported rule operator: {op!r}")
    actual = getattr(candidate, field, None)
    return actual == value if op == "eq" else actual in value


def evaluate(rules: Sequence[RuleDef], candidate: RecommendationCandidate) -> RuleEvaluationResult:
    """Evaluate every rule (already ordered by priority ascending) against one
    candidate. Every match is recorded — even a ``block`` — so the caller has
    a full audit trail; the caller decides whether to drop a blocked
    candidate."""
    applied: list[AppliedRule] = []
    blocked = requires_approval = escalated = False
    for rule in rules:
        if not all(_matches(condition, candidate) for condition in rule.conditions):
            continue
        applied.append(AppliedRule(rule.id, rule.name, rule.effect, rule.effect_params))
        if rule.effect is RuleEffect.BLOCK:
            blocked = True
        elif rule.effect is RuleEffect.REQUIRE_APPROVAL:
            requires_approval = True
        elif rule.effect is RuleEffect.FORCE_ESCALATE:
            escalated = True
    return RuleEvaluationResult(
        blocked=blocked,
        requires_approval=requires_approval,
        escalated=escalated,
        applied=tuple(applied),
    )
