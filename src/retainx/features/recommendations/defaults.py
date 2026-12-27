"""Built-in default action catalog (FR-REC-01).

Seeded once per org, the first time the recommendation engine touches an org
with no catalog yet (``has_any``). Costs and success probabilities are
starting defaults an org can edit — not fabricated test data, the same way
the health engine ships default pillar weights (ADR-0006).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from retainx.domain.entities import ActionCatalog
from retainx.domain.enums import ActionCategory
from retainx.domain.interfaces.repositories import ActionCatalogRepository

DEFAULT_ACTIONS: tuple[dict[str, Any], ...] = (
    {
        "code": "email",
        "name": "Retention email",
        "category": ActionCategory.TOUCH,
        "cost": "5",
        "success_prob": "0.10",
    },
    {
        "code": "discount",
        "name": "Discount offer",
        "category": ActionCategory.OFFER,
        "cost": "50",
        "success_prob": "0.25",
    },
    {
        "code": "free_trial",
        "name": "Extended free trial",
        "category": ActionCategory.OFFER,
        "cost": "20",
        "success_prob": "0.20",
    },
    {
        "code": "dedicated_manager",
        "name": "Assign dedicated account manager",
        "category": ActionCategory.SERVICE,
        "cost": "200",
        "success_prob": "0.35",
    },
    {
        "code": "education_campaign",
        "name": "Product education campaign",
        "category": ActionCategory.PROGRAM,
        "cost": "15",
        "success_prob": "0.12",
    },
    {
        "code": "priority_support",
        "name": "Priority support upgrade",
        "category": ActionCategory.SERVICE,
        "cost": "30",
        "success_prob": "0.22",
    },
    {
        "code": "phone_call",
        "name": "Personal outreach call",
        "category": ActionCategory.TOUCH,
        "cost": "25",
        "success_prob": "0.18",
    },
    {
        "code": "payment_plan_call",
        "name": "Payment plan negotiation call",
        "category": ActionCategory.TOUCH,
        "cost": "10",
        "success_prob": "0.30",
    },
    {
        "code": "loyalty_program",
        "name": "Loyalty program enrollment",
        "category": ActionCategory.PROGRAM,
        "cost": "40",
        "success_prob": "0.20",
    },
    {
        "code": "premium_value_review",
        "name": "Premium value review meeting",
        "category": ActionCategory.TOUCH,
        "cost": "60",
        "success_prob": "0.15",
    },
    {
        "code": "premium_upgrade_offer",
        "name": "Premium upgrade offer",
        "category": ActionCategory.OFFER,
        "cost": "0",
        "success_prob": "0.18",
    },
)


def ensure_default_actions(catalog_repo: ActionCatalogRepository, org_id: UUID) -> None:
    """Idempotent: does nothing once this org has any catalog entry."""
    if catalog_repo.has_any(org_id):
        return
    for spec in DEFAULT_ACTIONS:
        catalog_repo.add(
            ActionCatalog(
                id=uuid4(),
                org_id=org_id,
                code=spec["code"],
                name=spec["name"],
                category=spec["category"],
                default_cost=Decimal(spec["cost"]),
                default_success_prob=Decimal(spec["success_prob"]),
                parameters_schema={},
                is_active=True,
            )
        )
