"""Type coercion for imported cell values (FR-IMP-03).

Every function turns a raw source value (which may be a string, a number, or a
pandas missing sentinel) into a typed Python value, or raises
``FieldCoercionError`` with a human-readable message. ``is_missing`` centralizes
the definition of an empty cell so required/optional handling is consistent.
"""

from __future__ import annotations

import math
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

_TRUE_TOKENS = frozenset({"true", "t", "yes", "y", "1"})
_FALSE_TOKENS = frozenset({"false", "f", "no", "n", "0"})
_DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%Y/%m/%d")
_DATETIME_FALLBACKS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d")


class FieldCoercionError(ValueError):
    """A source value could not be coerced to the target field type."""


def is_missing(value: Any) -> bool:
    """True for None, NaN, or an all-whitespace string."""
    if value is None:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    return isinstance(value, str) and value.strip() == ""


def coerce_string(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, float) and value.is_integer():
        # Spreadsheet ids often arrive as floats (1001.0); keep them clean.
        return str(int(value))
    return str(value).strip()


def coerce_decimal(value: Any) -> Decimal:
    try:
        if isinstance(value, str):
            value = value.replace(",", "").replace("$", "").strip()
        result = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise FieldCoercionError(f"{value!r} is not a valid number") from exc
    if not result.is_finite():
        raise FieldCoercionError(f"{value!r} is not a finite number")
    return result


def coerce_int(value: Any) -> int:
    if isinstance(value, bool):
        raise FieldCoercionError(f"{value!r} is not a valid integer")
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not value.is_integer():
            raise FieldCoercionError(f"{value!r} is not a whole number")
        return int(value)
    try:
        return int(str(value).strip())
    except ValueError as exc:
        raise FieldCoercionError(f"{value!r} is not a valid integer") from exc


def coerce_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, int | float) and value in (0, 1):
        return bool(value)
    token = str(value).strip().lower()
    if token in _TRUE_TOKENS:
        return True
    if token in _FALSE_TOKENS:
        return False
    raise FieldCoercionError(f"{value!r} is not a valid true/false value")


def coerce_date(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()  # noqa: DTZ007  # date-only
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text).date()
    except ValueError as exc:
        raise FieldCoercionError(f"{value!r} is not a valid date (expected YYYY-MM-DD)") from exc


def coerce_datetime(value: Any) -> datetime:
    from datetime import UTC

    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=UTC)
    text = str(value).strip()
    try:
        parsed = datetime.fromisoformat(text)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    except ValueError:
        pass
    for fmt in _DATETIME_FALLBACKS:
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=UTC)  # noqa: DTZ007
        except ValueError:
            continue
    raise FieldCoercionError(f"{value!r} is not a valid date/time")


def coerce_enum(value: Any, allowed: tuple[str, ...]) -> str:
    token = coerce_string(value).lower()
    if token in allowed:
        return token
    raise FieldCoercionError(f"{value!r} must be one of: {', '.join(allowed)}")
