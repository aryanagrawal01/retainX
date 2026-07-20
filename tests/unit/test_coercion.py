from __future__ import annotations

import math
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from retainx.features.imports import coercion
from retainx.features.imports.coercion import FieldCoercionError


class TestIsMissing:
    @pytest.mark.parametrize("value", [None, float("nan"), "", "   "])
    def test_missing(self, value: object) -> None:
        assert coercion.is_missing(value)

    @pytest.mark.parametrize("value", ["x", 0, 0.0, "0", False])
    def test_present(self, value: object) -> None:
        assert not coercion.is_missing(value)


class TestString:
    def test_trims(self) -> None:
        assert coercion.coerce_string("  hi  ") == "hi"

    def test_float_id_becomes_clean_int_string(self) -> None:
        assert coercion.coerce_string(1001.0) == "1001"


class TestDecimal:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [("12.50", Decimal("12.50")), ("$1,299.00", Decimal("1299.00")), (42, Decimal("42"))],
    )
    def test_valid(self, raw: object, expected: Decimal) -> None:
        assert coercion.coerce_decimal(raw) == expected

    @pytest.mark.parametrize("raw", ["abc", "", float("inf")])
    def test_invalid(self, raw: object) -> None:
        with pytest.raises(FieldCoercionError):
            coercion.coerce_decimal(raw)


class TestInt:
    def test_valid(self) -> None:
        assert coercion.coerce_int("7") == 7
        assert coercion.coerce_int(7.0) == 7

    @pytest.mark.parametrize("raw", ["7.5", 7.5, "x", True])
    def test_invalid(self, raw: object) -> None:
        with pytest.raises(FieldCoercionError):
            coercion.coerce_int(raw)


class TestBool:
    @pytest.mark.parametrize("raw", ["true", "Yes", "1", 1, True])
    def test_true(self, raw: object) -> None:
        assert coercion.coerce_bool(raw) is True

    @pytest.mark.parametrize("raw", ["false", "N", "0", 0, False])
    def test_false(self, raw: object) -> None:
        assert coercion.coerce_bool(raw) is False

    def test_invalid(self) -> None:
        with pytest.raises(FieldCoercionError):
            coercion.coerce_bool("maybe")


class TestDate:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("2026-07-20", date(2026, 7, 20)),
            ("20/07/2026", date(2026, 7, 20)),
            (datetime(2026, 7, 20, 9, 0, tzinfo=UTC), date(2026, 7, 20)),
        ],
    )
    def test_valid(self, raw: object, expected: date) -> None:
        assert coercion.coerce_date(raw) == expected

    def test_invalid(self) -> None:
        with pytest.raises(FieldCoercionError):
            coercion.coerce_date("not-a-date")


class TestDatetime:
    def test_iso_naive_gets_utc(self) -> None:
        result = coercion.coerce_datetime("2026-07-20T09:30:00")
        assert result == datetime(2026, 7, 20, 9, 30, tzinfo=UTC)

    def test_date_only(self) -> None:
        result = coercion.coerce_datetime("2026-07-20")
        assert result == datetime(2026, 7, 20, tzinfo=UTC)

    def test_preserves_tz(self) -> None:
        result = coercion.coerce_datetime("2026-07-20T09:30:00+00:00")
        assert result.utcoffset() is not None

    def test_invalid(self) -> None:
        with pytest.raises(FieldCoercionError):
            coercion.coerce_datetime("nope")


class TestEnum:
    def test_valid_case_insensitive(self) -> None:
        assert coercion.coerce_enum("ACTIVE", ("active", "churned")) == "active"

    def test_invalid_lists_options(self) -> None:
        with pytest.raises(FieldCoercionError, match="active"):
            coercion.coerce_enum("dormant", ("active", "churned"))


def test_nan_is_missing_not_a_number() -> None:
    assert coercion.is_missing(math.nan)
