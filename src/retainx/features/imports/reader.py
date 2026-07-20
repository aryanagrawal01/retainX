"""Read an uploaded CSV/XLSX file into a pandas DataFrame (FR-IMP-01).

CSV cells are read as strings so coercion is fully deterministic; XLSX cells
keep their native types (dates, numbers) which the coercion layer also accepts.
Column names are stripped of surrounding whitespace.
"""

from __future__ import annotations

from io import BytesIO

import pandas as pd

from retainx.core.exceptions import UnsupportedFileError

CSV_EXTENSIONS = (".csv",)
EXCEL_EXTENSIONS = (".xlsx", ".xls")
ALLOWED_EXTENSIONS = CSV_EXTENSIONS + EXCEL_EXTENSIONS


def _extension(filename: str) -> str:
    dot = filename.rfind(".")
    return filename[dot:].lower() if dot != -1 else ""


def read_tabular(filename: str, content: bytes) -> pd.DataFrame:
    """Parse ``content`` into a DataFrame based on the filename extension.

    Raises:
        UnsupportedFileError: unknown extension, unreadable content, or a file
            with no columns.
    """
    ext = _extension(filename)
    try:
        if ext in CSV_EXTENSIONS:
            frame = pd.read_csv(BytesIO(content), dtype=str)
        elif ext in EXCEL_EXTENSIONS:
            frame = pd.read_excel(BytesIO(content), engine="openpyxl")
        else:
            raise UnsupportedFileError(
                f"Unsupported file type {ext!r}; allowed: {', '.join(ALLOWED_EXTENSIONS)}"
            )
    except UnsupportedFileError:
        raise
    except Exception as exc:  # noqa: BLE001  # any parser failure -> one clean error
        raise UnsupportedFileError(f"Could not read {filename!r}: {exc}") from exc

    frame.columns = [str(col).strip() for col in frame.columns]
    if frame.shape[1] == 0:
        raise UnsupportedFileError(f"{filename!r} has no columns")
    return frame


def source_columns(filename: str, content: bytes) -> list[str]:
    """The source column names, for building a column-mapping UI."""
    return list(read_tabular(filename, content).columns)
