"""Validation-engine behavior across entity types (FR-IMP-03)."""

from __future__ import annotations

from decimal import Decimal

import pandas as pd

from retainx.domain.enums import CustomerStatus, ImportEntityType, TransactionType
from retainx.domain.read_models import CustomerUpsert, TransactionInsert
from retainx.features.imports.spec import spec_for
from retainx.features.imports.validation import validate_frame

CUSTOMERS = spec_for(ImportEntityType.CUSTOMERS)
TRANSACTIONS = spec_for(ImportEntityType.TRANSACTIONS)


def _customers_frame(rows: list[dict[str, object]]) -> pd.DataFrame:
    return pd.DataFrame(rows, dtype=object)


class TestCustomers:
    def test_all_valid_rows_build_records(self) -> None:
        frame = _customers_frame(
            [
                {"ext": "C1", "nm": "Acme", "rev": "100.50", "st": "active"},
                {"ext": "C2", "nm": "Globex", "rev": "200", "st": "churned"},
            ]
        )
        mapping = {"ext": "external_customer_id", "nm": "name", "rev": "mrr", "st": "status"}
        report = validate_frame(frame, mapping, CUSTOMERS)

        assert report.is_fully_valid
        assert report.valid_row_count == 2
        first = report.valid_records[0]
        assert isinstance(first, CustomerUpsert)
        assert first.mrr == Decimal("100.50")
        assert first.status is CustomerStatus.ACTIVE

    def test_missing_required_field_is_row_error(self) -> None:
        frame = _customers_frame([{"ext": "C1", "nm": ""}])
        report = validate_frame(frame, {"ext": "external_customer_id", "nm": "name"}, CUSTOMERS)
        assert report.valid_row_count == 0
        assert report.invalid_row_count == 1
        assert report.row_errors[0].field == "name"
        assert report.row_errors[0].row_number == 2  # header is row 1

    def test_bad_number_is_row_error(self) -> None:
        frame = _customers_frame([{"ext": "C1", "nm": "Acme", "rev": "lots"}])
        report = validate_frame(
            frame,
            {"ext": "external_customer_id", "nm": "name", "rev": "mrr"},
            CUSTOMERS,
        )
        assert report.invalid_row_count == 1
        assert report.row_errors[0].field == "mrr"

    def test_negative_mrr_violates_range(self) -> None:
        frame = _customers_frame([{"ext": "C1", "nm": "Acme", "rev": "-5"}])
        report = validate_frame(
            frame,
            {"ext": "external_customer_id", "nm": "name", "rev": "mrr"},
            CUSTOMERS,
        )
        assert report.invalid_row_count == 1
        assert ">= 0" in report.row_errors[0].message

    def test_duplicate_external_id_flags_later_row(self) -> None:
        frame = _customers_frame(
            [
                {"ext": "C1", "nm": "Acme"},
                {"ext": "C1", "nm": "Acme Again"},
            ]
        )
        report = validate_frame(frame, {"ext": "external_customer_id", "nm": "name"}, CUSTOMERS)
        assert report.valid_row_count == 1  # first wins
        assert report.invalid_row_count == 1
        assert "duplicate" in report.row_errors[0].message

    def test_unmapped_columns_become_attributes(self) -> None:
        frame = _customers_frame(
            [{"ext": "C1", "nm": "Acme", "Segment": "Enterprise", "Tier": "Gold"}]
        )
        report = validate_frame(frame, {"ext": "external_customer_id", "nm": "name"}, CUSTOMERS)
        record = report.valid_records[0]
        assert isinstance(record, CustomerUpsert)
        assert record.attributes == {"Segment": "Enterprise", "Tier": "Gold"}

    def test_missing_optional_defaults_applied_in_record(self) -> None:
        frame = _customers_frame([{"ext": "C1", "nm": "Acme"}])
        report = validate_frame(frame, {"ext": "external_customer_id", "nm": "name"}, CUSTOMERS)
        record = report.valid_records[0]
        assert isinstance(record, CustomerUpsert)
        assert record.mrr == Decimal("0")
        assert record.status is CustomerStatus.ACTIVE


class TestTransactions:
    def test_valid_transaction_row(self) -> None:
        frame = pd.DataFrame(
            [{"cid": "C1", "when": "2026-07-20", "amt": "50", "kind": "purchase"}],
            dtype=object,
        )
        mapping = {
            "cid": "external_customer_id",
            "when": "occurred_at",
            "amt": "amount",
            "kind": "type",
        }
        report = validate_frame(frame, mapping, TRANSACTIONS)
        assert report.is_fully_valid
        record = report.valid_records[0]
        assert isinstance(record, TransactionInsert)
        assert record.type is TransactionType.PURCHASE

    def test_invalid_enum_rejected(self) -> None:
        frame = pd.DataFrame(
            [{"cid": "C1", "when": "2026-07-20", "amt": "50", "kind": "bribe"}],
            dtype=object,
        )
        mapping = {
            "cid": "external_customer_id",
            "when": "occurred_at",
            "amt": "amount",
            "kind": "type",
        }
        report = validate_frame(frame, mapping, TRANSACTIONS)
        assert report.invalid_row_count == 1
        assert report.row_errors[0].field == "type"

    def test_no_dedup_for_events(self) -> None:
        # Events legitimately repeat; the same customer id is not a duplicate.
        frame = pd.DataFrame(
            [
                {"cid": "C1", "when": "2026-07-20", "amt": "50", "kind": "purchase"},
                {"cid": "C1", "when": "2026-07-21", "amt": "60", "kind": "renewal"},
            ],
            dtype=object,
        )
        mapping = {
            "cid": "external_customer_id",
            "when": "occurred_at",
            "amt": "amount",
            "kind": "type",
        }
        report = validate_frame(frame, mapping, TRANSACTIONS)
        assert report.valid_row_count == 2


def test_empty_frame_yields_zero_rows() -> None:
    frame = pd.DataFrame(columns=["ext", "nm"], dtype=object)
    report = validate_frame(frame, {"ext": "external_customer_id", "nm": "name"}, CUSTOMERS)
    assert report.total_rows == 0
    assert report.valid_row_count == 0
