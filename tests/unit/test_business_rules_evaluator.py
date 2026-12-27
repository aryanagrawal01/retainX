"""Deterministic business-rule evaluation (FR-BRE-01/03)."""

from __future__ import annotations

from uuid import uuid4

from retainx.domain.enums import RuleEffect
from retainx.features.business_rules.evaluator import (
    RecommendationCandidate,
    RuleDef,
    evaluate,
)


def _rule(
    priority: int,
    conditions: list[dict[str, object]],
    effect: RuleEffect,
    params: dict[str, object] | None = None,
) -> RuleDef:
    return RuleDef(
        id=uuid4(),
        name=f"rule-{priority}",
        priority=priority,
        conditions=tuple(conditions),
        effect=effect,
        effect_params=params or {},
    )


def test_no_matching_rules_yields_clean_result() -> None:
    candidate = RecommendationCandidate(action_code="email", value_tier="Gold", risk_band="high")
    result = evaluate([], candidate)
    assert result == evaluate(
        [_rule(10, [{"field": "action_code", "op": "eq", "value": "discount"}], RuleEffect.BLOCK)],
        candidate,
    )
    assert not result.blocked
    assert result.applied == ()


def test_eq_condition_matches() -> None:
    rule = _rule(
        10, [{"field": "value_tier", "op": "eq", "value": "Platinum"}], RuleEffect.FORCE_ESCALATE
    )
    match = evaluate([rule], RecommendationCandidate("email", "Platinum", "high"))
    no_match = evaluate([rule], RecommendationCandidate("email", "Gold", "high"))
    assert match.escalated is True
    assert no_match.escalated is False


def test_in_condition_matches() -> None:
    rule = _rule(
        10,
        [{"field": "value_tier", "op": "in", "value": ["Bronze", "Silver"]}],
        RuleEffect.CAP_DISCOUNT,
        {"max_discount_pct": 20},
    )
    assert evaluate([rule], RecommendationCandidate("discount", "Bronze", "low")).applied
    assert not evaluate([rule], RecommendationCandidate("discount", "Gold", "low")).applied


def test_all_conditions_must_match() -> None:
    rule = _rule(
        10,
        [
            {"field": "action_code", "op": "eq", "value": "discount"},
            {"field": "value_tier", "op": "in", "value": ["Bronze", "Silver"]},
        ],
        RuleEffect.CAP_DISCOUNT,
    )
    partial = evaluate([rule], RecommendationCandidate("discount", "Platinum", "low"))
    full = evaluate([rule], RecommendationCandidate("discount", "Bronze", "low"))
    assert not partial.applied
    assert full.applied


def test_block_effect_sets_blocked_flag() -> None:
    rule = _rule(10, [{"field": "action_code", "op": "eq", "value": "discount"}], RuleEffect.BLOCK)
    result = evaluate([rule], RecommendationCandidate("discount", None, "low"))
    assert result.blocked is True


def test_every_matching_rule_is_recorded_even_after_a_block() -> None:
    block = _rule(10, [{"field": "action_code", "op": "eq", "value": "email"}], RuleEffect.BLOCK)
    escalate = _rule(
        20, [{"field": "action_code", "op": "eq", "value": "email"}], RuleEffect.FORCE_ESCALATE
    )
    result = evaluate([block, escalate], RecommendationCandidate("email", None, "low"))
    assert result.blocked is True
    assert result.escalated is True
    assert len(result.applied) == 2


def test_rules_are_evaluated_in_priority_order() -> None:
    low_priority = _rule(
        5, [{"field": "action_code", "op": "eq", "value": "email"}], RuleEffect.REQUIRE_APPROVAL
    )
    high_priority = _rule(
        50, [{"field": "action_code", "op": "eq", "value": "email"}], RuleEffect.FORCE_ESCALATE
    )
    # Pass already priority-sorted (the caller's responsibility, mirroring the
    # repository's list_active_ordered contract).
    result = evaluate([low_priority, high_priority], RecommendationCandidate("email", None, "low"))
    assert [a.name for a in result.applied] == ["rule-5", "rule-50"]
