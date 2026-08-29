"""JSON serialization for the HTTP layer.

The service layer speaks ``snake_case`` Pydantic DTOs; the browser client
speaks ``camelCase``. Rather than maintain a parallel set of response models,
responses are recursively re-keyed on the way out and requests on the way in.
This keeps the adapter thin — no DTO is redefined here, only renamed.
"""

from __future__ import annotations

import datetime as dt
import decimal
import enum
import uuid
from typing import Any, cast

from pydantic import BaseModel


def to_camel(name: str) -> str:
    head, *rest = name.split("_")
    return head + "".join(word.capitalize() for word in rest)


def to_snake(name: str) -> str:
    return "".join(f"_{c.lower()}" if c.isupper() else c for c in name)


def _primitive(value: Any) -> Any:
    """Convert a Python value into something ``json.dumps`` accepts.

    ``Decimal`` becomes ``float`` deliberately: every Decimal in this domain is
    money or a rate that the UI formats for display, never a value the frontend
    does exact arithmetic on.
    """
    if isinstance(value, enum.Enum):
        return value.value
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, dt.datetime | dt.date):
        return value.isoformat()
    return value


def camelize(value: Any) -> Any:
    """Recursively convert keys to camelCase and values to JSON primitives."""
    if isinstance(value, BaseModel):
        return camelize(value.model_dump())
    if isinstance(value, dict):
        return {to_camel(str(k)): camelize(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set):
        return [camelize(v) for v in value]
    return _primitive(value)


def camelize_dict(value: Any) -> dict[str, Any]:
    """``camelize`` for a value the caller knows is an object, not a list.

    The recursive ``camelize`` is genuinely polymorphic, so it can only be
    typed ``Any``. Handlers do know the shape they asked for, and narrowing it
    here keeps that knowledge in one place instead of a cast per route.
    """
    return cast(dict[str, Any], camelize(value))


def camelize_list(value: Any) -> list[dict[str, Any]]:
    """``camelize`` for a value the caller knows is a sequence of objects."""
    return cast(list[dict[str, Any]], camelize(value))


def decamelize(value: Any) -> Any:
    """Recursively convert incoming camelCase keys back to snake_case."""
    if isinstance(value, dict):
        return {to_snake(str(k)): decamelize(v) for k, v in value.items()}
    if isinstance(value, list):
        return [decamelize(v) for v in value]
    return value
