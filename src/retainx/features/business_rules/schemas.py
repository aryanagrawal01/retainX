"""Business-rule DTOs (the service-layer contract)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from retainx.domain.entities import BusinessRule
from retainx.domain.enums import RuleEffect


class BusinessRuleDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    name: str
    priority: int
    conditions: list[dict[str, Any]]
    effect: RuleEffect
    effect_params: dict[str, Any]
    is_active: bool

    @classmethod
    def from_entity(cls, rule: BusinessRule) -> BusinessRuleDTO:
        return cls(
            id=rule.id,
            name=rule.name,
            priority=rule.priority,
            conditions=list(rule.conditions),
            effect=rule.effect,
            effect_params=dict(rule.effect_params),
            is_active=rule.is_active,
        )


class CreateRuleRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str = Field(min_length=1, max_length=200)
    priority: int = Field(default=100)
    conditions: list[dict[str, Any]]
    effect: RuleEffect
    effect_params: dict[str, Any] = Field(default_factory=dict)


class UpdateRuleRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str = Field(min_length=1, max_length=200)
    priority: int
    conditions: list[dict[str, Any]]
    effect_params: dict[str, Any] = Field(default_factory=dict)
