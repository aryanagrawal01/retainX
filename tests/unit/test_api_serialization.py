"""The HTTP layer's camelCase/snake_case bridge and JSON primitive coercion."""

from __future__ import annotations

import datetime as dt
import decimal
import enum
import uuid

from pydantic import BaseModel

from retainx.api.serialization import (
    camelize,
    camelize_dict,
    camelize_list,
    decamelize,
    to_camel,
    to_snake,
)


class _Colour(enum.Enum):
    RED = "red"


class _Model(BaseModel):
    external_customer_id: str
    mrr: decimal.Decimal


def test_to_camel_joins_words_and_leaves_single_words_alone() -> None:
    assert to_camel("external_customer_id") == "externalCustomerId"
    assert to_camel("mrr") == "mrr"
    assert to_camel("") == ""


def test_to_snake_splits_on_capitals() -> None:
    assert to_snake("externalCustomerId") == "external_customer_id"
    assert to_snake("mrr") == "mrr"


def test_camelize_rekeys_nested_dicts_and_lists() -> None:
    payload = {"customer_name": "Acme", "risk_bands": [{"band_name": "high"}]}
    assert camelize(payload) == {"customerName": "Acme", "riskBands": [{"bandName": "high"}]}


def test_camelize_coerces_json_hostile_primitives() -> None:
    ident = uuid.uuid4()
    moment = dt.datetime(2026, 1, 2, 3, 4, 5, tzinfo=dt.UTC)

    out = camelize(
        {
            "an_id": ident,
            "a_colour": _Colour.RED,
            # Decimal becomes float deliberately: money the UI formats, never
            # a value the client does exact arithmetic on.
            "some_money": decimal.Decimal("10.50"),
            "at_time": moment,
            "on_date": moment.date(),
            "nothing": None,
        }
    )

    assert out == {
        "anId": str(ident),
        "aColour": "red",
        "someMoney": 10.5,
        "atTime": moment.isoformat(),
        "onDate": moment.date().isoformat(),
        "nothing": None,
    }


def test_camelize_unwraps_pydantic_models() -> None:
    out = camelize(_Model(external_customer_id="C1", mrr=decimal.Decimal("99")))
    assert out == {"externalCustomerId": "C1", "mrr": 99.0}


def test_camelize_normalises_every_sequence_kind_to_a_list() -> None:
    assert camelize(("a", "b")) == ["a", "b"]
    assert camelize({"only"}) == ["only"]


def test_camelize_dict_and_list_narrow_the_polymorphic_return() -> None:
    assert camelize_dict({"a_b": 1}) == {"aB": 1}
    assert camelize_list([{"a_b": 1}]) == [{"aB": 1}]


def test_decamelize_is_the_inverse_for_incoming_payloads() -> None:
    assert decamelize({"riskBands": [{"bandName": "high"}]}) == {
        "risk_bands": [{"band_name": "high"}]
    }
    assert decamelize("untouched") == "untouched"
