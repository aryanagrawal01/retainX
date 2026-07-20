from __future__ import annotations

import pytest

from retainx.core.exceptions import ValidationError
from retainx.domain.enums import ImportEntityType
from retainx.features.imports.mapping import (
    field_to_source,
    suggest_mapping,
    validate_mapping,
)
from retainx.features.imports.spec import spec_for

CUSTOMERS = spec_for(ImportEntityType.CUSTOMERS)


class TestSuggest:
    def test_exact_and_synonym_matches(self) -> None:
        columns = ["Customer ID", "Name", "Monthly Revenue", "Region"]
        suggestion = suggest_mapping(columns, CUSTOMERS)
        assert suggestion["Customer ID"] == "external_customer_id"
        assert suggestion["Name"] == "name"
        assert suggestion["Monthly Revenue"] == "mrr"
        assert suggestion["Region"] == "region"

    def test_unknown_columns_are_not_mapped(self) -> None:
        suggestion = suggest_mapping(["Favourite Colour"], CUSTOMERS)
        assert suggestion == {}

    def test_a_field_is_only_suggested_once(self) -> None:
        # Two columns both normalize toward external_customer_id; only one wins.
        suggestion = suggest_mapping(["Customer ID", "customer_id"], CUSTOMERS)
        assert list(suggestion.values()).count("external_customer_id") == 1


class TestValidate:
    def test_accepts_complete_mapping(self) -> None:
        validate_mapping({"A": "external_customer_id", "B": "name"}, CUSTOMERS)

    def test_missing_required_field_rejected(self) -> None:
        with pytest.raises(ValidationError, match="name"):
            validate_mapping({"A": "external_customer_id"}, CUSTOMERS)

    def test_unknown_target_field_rejected(self) -> None:
        with pytest.raises(ValidationError, match="unknown field"):
            validate_mapping({"A": "external_customer_id", "B": "name", "C": "nonsense"}, CUSTOMERS)

    def test_duplicate_target_rejected(self) -> None:
        with pytest.raises(ValidationError, match="more than one column"):
            validate_mapping({"A": "external_customer_id", "B": "name", "C": "name"}, CUSTOMERS)


def test_field_to_source_inverts() -> None:
    assert field_to_source({"Col A": "name", "Col B": "email"}) == {
        "name": "Col A",
        "email": "Col B",
    }
