from __future__ import annotations

from io import BytesIO

import pandas as pd
import pytest

from retainx.core.exceptions import UnsupportedFileError
from retainx.features.imports.reader import read_tabular, source_columns


def _csv_bytes() -> bytes:
    return b"external_id,name,mrr\nC1,Acme,100\nC2,Globex,200\n"


def _xlsx_bytes() -> bytes:
    frame = pd.DataFrame({"external_id": ["C1"], "name": ["Acme"], "mrr": [100]})
    buffer = BytesIO()
    frame.to_excel(buffer, index=False, engine="openpyxl")
    return buffer.getvalue()


def test_reads_csv() -> None:
    frame = read_tabular("customers.csv", _csv_bytes())
    assert list(frame.columns) == ["external_id", "name", "mrr"]
    assert len(frame) == 2


def test_reads_xlsx() -> None:
    frame = read_tabular("customers.xlsx", _xlsx_bytes())
    assert list(frame.columns) == ["external_id", "name", "mrr"]
    assert len(frame) == 1


def test_strips_column_whitespace() -> None:
    frame = read_tabular("c.csv", b" external_id , name \nC1,Acme\n")
    assert list(frame.columns) == ["external_id", "name"]


def test_unknown_extension_rejected() -> None:
    with pytest.raises(UnsupportedFileError, match="Unsupported"):
        read_tabular("data.json", b"{}")


def test_unreadable_content_rejected() -> None:
    with pytest.raises(UnsupportedFileError):
        read_tabular("data.xlsx", b"not a real spreadsheet")


def test_source_columns_helper() -> None:
    assert source_columns("c.csv", _csv_bytes()) == ["external_id", "name", "mrr"]
