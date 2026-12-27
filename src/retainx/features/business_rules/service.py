"""BusinessRuleService: CRUD over org-defined recommendation guardrails
(FR-BRE-04). Admin-only, matching ARCHITECTURE.md section 17.3 ("Manage org,
users, settings, rules" -> Admin).

Evaluation itself (section 16.1 step 3) is a pure function
(``business_rules/evaluator.py``) called directly by
``RecommendationService`` inside its own transaction — not a method here —
so generating recommendations never opens two units of work at once.
"""

from __future__ import annotations

from collections.abc import Callable
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from retainx.core.auth_context import AuthContext
from retainx.core.authz import AccessGuard, Permission
from retainx.core.exceptions import NotFoundError
from retainx.domain.entities import BusinessRule
from retainx.domain.interfaces.repositories import BusinessRuleRepository
from retainx.domain.interfaces.uow import UnitOfWorkFactory
from retainx.features.audit.actions import AuditAction
from retainx.features.audit.service import AuditWriter
from retainx.features.business_rules.defaults import ensure_default_rules
from retainx.features.business_rules.schemas import (
    BusinessRuleDTO,
    CreateRuleRequest,
    UpdateRuleRequest,
)

RuleRepoFactory = Callable[[Session], BusinessRuleRepository]


class BusinessRuleService:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        rules: RuleRepoFactory,
        audit: AuditWriter,
        guard: AccessGuard,
    ) -> None:
        self._uow_factory = uow_factory
        self._rules = rules
        self._audit = audit
        self._guard = guard

    def list_rules(self, ctx: AuthContext) -> list[BusinessRuleDTO]:
        self._guard.require(ctx, Permission.RULE_MANAGE)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            repo = self._rules(uow.session)
            ensure_default_rules(repo, ctx.org_id, ctx.user_id)
            # Sessions are not autoflushed (infrastructure/db/session.py); the
            # lazy-seed inserts above must be visible to list_all below.
            uow.session.flush()
            dtos = [BusinessRuleDTO.from_entity(rule) for rule in repo.list_all(ctx.org_id)]
            uow.commit()
            return dtos

    def create_rule(self, ctx: AuthContext, req: CreateRuleRequest) -> BusinessRuleDTO:
        self._guard.require(ctx, Permission.RULE_MANAGE)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            rule = BusinessRule(
                id=uuid4(),
                org_id=ctx.org_id,
                name=req.name,
                priority=req.priority,
                conditions=req.conditions,
                effect=req.effect,
                effect_params=req.effect_params,
                is_active=True,
                created_by=ctx.user_id,
            )
            self._rules(uow.session).add(rule)
            self._audit.record_in(
                uow.session,
                org_id=ctx.org_id,
                actor_id=ctx.user_id,
                action=AuditAction.RULE_CREATED,
                entity_type="business_rule",
                entity_id=rule.id,
                detail={"name": rule.name, "effect": rule.effect.value},
            )
            dto = BusinessRuleDTO.from_entity(rule)
            uow.commit()
            return dto

    def update_rule(
        self, ctx: AuthContext, rule_id: UUID, req: UpdateRuleRequest
    ) -> BusinessRuleDTO:
        self._guard.require(ctx, Permission.RULE_MANAGE)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            repo = self._rules(uow.session)
            rule = repo.get(ctx.org_id, rule_id)
            if rule is None:
                raise NotFoundError("BusinessRule", str(rule_id))
            repo.update(
                ctx.org_id,
                rule_id,
                name=req.name,
                priority=req.priority,
                conditions=req.conditions,
                effect_params=req.effect_params,
            )
            self._audit.record_in(
                uow.session,
                org_id=ctx.org_id,
                actor_id=ctx.user_id,
                action=AuditAction.RULE_UPDATED,
                entity_type="business_rule",
                entity_id=rule.id,
                detail={"name": req.name},
            )
            dto = BusinessRuleDTO.from_entity(rule)
            uow.commit()
            return dto

    def toggle_rule(self, ctx: AuthContext, rule_id: UUID, is_active: bool) -> BusinessRuleDTO:
        self._guard.require(ctx, Permission.RULE_MANAGE)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            repo = self._rules(uow.session)
            rule = repo.get(ctx.org_id, rule_id)
            if rule is None:
                raise NotFoundError("BusinessRule", str(rule_id))
            repo.set_active(ctx.org_id, rule_id, is_active)
            self._audit.record_in(
                uow.session,
                org_id=ctx.org_id,
                actor_id=ctx.user_id,
                action=AuditAction.RULE_TOGGLED,
                entity_type="business_rule",
                entity_id=rule.id,
                detail={"is_active": is_active},
            )
            dto = BusinessRuleDTO.from_entity(rule)
            uow.commit()
            return dto

    def delete_rule(self, ctx: AuthContext, rule_id: UUID) -> None:
        self._guard.require(ctx, Permission.RULE_MANAGE)
        with self._uow_factory() as uow:
            uow.bind_org(ctx.org_id)
            repo = self._rules(uow.session)
            if repo.get(ctx.org_id, rule_id) is None:
                raise NotFoundError("BusinessRule", str(rule_id))
            repo.delete(ctx.org_id, rule_id)
            self._audit.record_in(
                uow.session,
                org_id=ctx.org_id,
                actor_id=ctx.user_id,
                action=AuditAction.RULE_DELETED,
                entity_type="business_rule",
                entity_id=rule_id,
                detail={},
            )
            uow.commit()
