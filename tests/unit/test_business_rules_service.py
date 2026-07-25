"""BusinessRuleService: CRUD, default seeding, admin-only RBAC (FR-BRE-04)."""

from __future__ import annotations

from uuid import uuid4

import pytest

from retainx.core.exceptions import NotFoundError, PermissionDeniedError
from retainx.domain.enums import Role, RuleEffect
from retainx.features.business_rules.schemas import CreateRuleRequest, UpdateRuleRequest
from tests.harness import Harness


@pytest.fixture()
def harness() -> Harness:
    return Harness()


@pytest.fixture()
def admin_ctx(harness: Harness):  # noqa: ANN201
    org = harness.seed_org()
    return harness.ctx_for(harness.seed_member(org, role=Role.ADMIN))


class TestDefaultSeeding:
    def test_list_rules_seeds_defaults_once(
        self, harness: Harness, admin_ctx
    ) -> None:  # noqa: ANN001
        rules = harness.business_rule_service.list_rules(admin_ctx)
        assert len(rules) == 3
        again = harness.business_rule_service.list_rules(admin_ctx)
        assert len(again) == 3  # idempotent, no duplicates

    def test_defaults_cover_the_three_documented_policies(
        self, harness: Harness, admin_ctx
    ) -> None:  # noqa: ANN001
        rules = harness.business_rule_service.list_rules(admin_ctx)
        effects = {r.effect for r in rules}
        assert effects == {
            RuleEffect.CAP_DISCOUNT,
            RuleEffect.FORCE_ESCALATE,
            RuleEffect.REQUIRE_APPROVAL,
        }


class TestCrud:
    def test_create_update_toggle_delete(self, harness: Harness, admin_ctx) -> None:  # noqa: ANN001
        created = harness.business_rule_service.create_rule(
            admin_ctx,
            CreateRuleRequest(
                name="No email for critical risk",
                priority=5,
                conditions=[{"field": "risk_band", "op": "eq", "value": "critical"}],
                effect=RuleEffect.BLOCK,
            ),
        )
        assert created.priority == 5
        assert harness.audit_repo.has_action(admin_ctx.org_id, "rule.created")

        updated = harness.business_rule_service.update_rule(
            admin_ctx,
            created.id,
            UpdateRuleRequest(
                name="Renamed", priority=1, conditions=created.conditions, effect_params={}
            ),
        )
        assert updated.name == "Renamed"
        assert updated.priority == 1
        assert harness.audit_repo.has_action(admin_ctx.org_id, "rule.updated")

        toggled = harness.business_rule_service.toggle_rule(admin_ctx, created.id, False)
        assert toggled.is_active is False
        assert harness.audit_repo.has_action(admin_ctx.org_id, "rule.toggled")

        harness.business_rule_service.delete_rule(admin_ctx, created.id)
        assert harness.audit_repo.has_action(admin_ctx.org_id, "rule.deleted")
        remaining_ids = {r.id for r in harness.business_rule_service.list_rules(admin_ctx)}
        assert created.id not in remaining_ids

    def test_update_unknown_rule_raises(self, harness: Harness, admin_ctx) -> None:  # noqa: ANN001
        with pytest.raises(NotFoundError):
            harness.business_rule_service.update_rule(
                admin_ctx,
                uuid4(),
                UpdateRuleRequest(name="x", priority=1, conditions=[], effect_params={}),
            )

    def test_delete_unknown_rule_raises(self, harness: Harness, admin_ctx) -> None:  # noqa: ANN001
        with pytest.raises(NotFoundError):
            harness.business_rule_service.delete_rule(admin_ctx, uuid4())


class TestGuards:
    def test_only_admin_can_manage_rules(self, harness: Harness) -> None:
        org = harness.seed_org()
        for role in Role:
            if role is Role.ADMIN:
                continue
            ctx = harness.ctx_for(harness.seed_member(org, role=role))
            with pytest.raises(PermissionDeniedError):
                harness.business_rule_service.list_rules(ctx)
        assert harness.audit_repo.has_action(org.id, "permission.denied")
