"""Built-in default business rules (FR-BRE-02).

Seeded once per org, the first time either the rules admin UI or the
recommendation engine touches an org with no rules yet (``has_any``).
"""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

from retainx.domain.entities import BusinessRule
from retainx.domain.enums import RuleEffect
from retainx.domain.interfaces.repositories import BusinessRuleRepository

DEFAULT_RULES: tuple[dict[str, Any], ...] = (
    {
        "name": "Cap discounts for low-value customers",
        "priority": 10,
        "conditions": [
            {"field": "action_code", "op": "eq", "value": "discount"},
            {"field": "value_tier", "op": "in", "value": ["Bronze", "Silver"]},
        ],
        "effect": RuleEffect.CAP_DISCOUNT,
        "effect_params": {"max_discount_pct": 20},
    },
    {
        "name": "Escalate Platinum accounts",
        "priority": 20,
        "conditions": [{"field": "value_tier", "op": "eq", "value": "Platinum"}],
        "effect": RuleEffect.FORCE_ESCALATE,
        "effect_params": {},
    },
    {
        "name": "VIP actions require manager approval",
        "priority": 30,
        "conditions": [{"field": "value_tier", "op": "eq", "value": "Platinum"}],
        "effect": RuleEffect.REQUIRE_APPROVAL,
        "effect_params": {},
    },
)


def ensure_default_rules(
    rules_repo: BusinessRuleRepository, org_id: UUID, created_by: UUID
) -> None:
    """Idempotent: does nothing once this org has any rule (default or
    custom) — an org that deletes down to zero rules stays at zero."""
    if rules_repo.has_any(org_id):
        return
    for spec in DEFAULT_RULES:
        rules_repo.add(
            BusinessRule(
                id=uuid4(),
                org_id=org_id,
                name=spec["name"],
                priority=spec["priority"],
                conditions=spec["conditions"],
                effect=spec["effect"],
                effect_params=spec["effect_params"],
                is_active=True,
                created_by=created_by,
            )
        )
