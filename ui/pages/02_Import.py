"""Batch customer-data import wizard: upload, map, validate, and import files.

Each file becomes an independent import job, while the UI lets users prepare
and execute several files in one pass.
"""

from __future__ import annotations

import contextlib
from typing import Any

import streamlit as st
from auth_gate import get_facade, require_authenticated

from retainx.core.exceptions import RetainXError
from retainx.domain.enums import ImportEntityType, ImportJobStatus, Role

st.set_page_config(page_title="RetainX — Import", page_icon="📥", layout="wide")

facade = get_facade()
ctx = require_authenticated(facade)

st.title("📥 Import customer data")

if ctx.role not in (Role.ADMIN, Role.ANALYST):
    st.info("Data import is available to admins and analysts.")
    st.stop()

_STATE = "import_wizard"
if _STATE not in st.session_state:
    st.session_state[_STATE] = {"step": "upload", "batch_id": 0}
wizard = st.session_state[_STATE]

_ENTITY_TYPES = list(ImportEntityType)
_ENTITY_LABELS = {entity.value: entity.value.replace("_", " ").title() for entity in _ENTITY_TYPES}


def _reset() -> None:
    st.session_state[_STATE] = {
        "step": "upload",
        "batch_id": wizard.get("batch_id", 0) + 1,
    }


def _guess_entity(filename: str) -> ImportEntityType:
    name = filename.lower()
    for entity_type in _ENTITY_TYPES:
        if entity_type.value.rstrip("s") in name or entity_type.value in name:
            return entity_type
    return ImportEntityType.CUSTOMERS


def _mapping_widgets(item: dict[str, Any], file_index: int) -> dict[str, str]:
    preview = item["preview"]
    options = ["(ignore)"] + [field.name for field in preview.canonical_fields]
    labels = {
        field.name: f"{field.label}{' *' if field.required else ''}"
        for field in preview.canonical_fields
    }
    labels["(ignore)"] = "(ignore)"
    mapping: dict[str, str] = {}

    for column in preview.source_columns:
        suggested = item["mapping"].get(column, "(ignore)")
        index = options.index(suggested) if suggested in options else 0
        key = f"map_{wizard['batch_id']}_{file_index}_{column}"
        chosen = st.selectbox(
            f"Source column: **{column}**",
            options,
            index=index,
            format_func=lambda value: labels[value],
            key=key,
        )
        if chosen != "(ignore)":
            mapping[column] = chosen
    return mapping


st.caption(
    "Select multiple CSV or Excel files. Choose the data type for each file, "
    "map its columns, then validate and import the batch."
)

if wizard.get("step") == "upload":
    uploaded_files = st.file_uploader(
        "CSV or Excel files",
        type=["csv", "xlsx", "xls"],
        accept_multiple_files=True,
        key=f"import_files_{wizard['batch_id']}",
    )

    if uploaded_files:
        st.subheader("1. Choose the data type for each file")
        entity_by_file: dict[int, ImportEntityType] = {}
        for index, uploaded in enumerate(uploaded_files):
            left, right = st.columns([2, 3])
            left.write(f"**{uploaded.name}**")
            guessed = _guess_entity(uploaded.name)
            default_index = _ENTITY_TYPES.index(guessed)
            selected = right.selectbox(
                f"Data type for {uploaded.name}",
                _ENTITY_TYPES,
                index=default_index,
                format_func=lambda entity: _ENTITY_LABELS[entity.value],
                key=f"entity_{wizard['batch_id']}_{index}",
                label_visibility="collapsed",
            )
            entity_by_file[index] = selected

        if st.button("Preview and map all files", type="primary"):
            files: list[dict[str, Any]] = []
            errors: list[tuple[str, str]] = []
            for index, uploaded in enumerate(uploaded_files):
                entity_type = entity_by_file[index]
                content = uploaded.getvalue()
                try:
                    preview = facade.preview_import(ctx, entity_type, uploaded.name, content)
                except RetainXError as exc:
                    errors.append((uploaded.name, str(exc)))
                    continue
                files.append(
                    {
                        "entity_type": entity_type.value,
                        "filename": uploaded.name,
                        "content": content,
                        "preview": preview,
                        "mapping": dict(preview.suggested_mapping),
                    }
                )

            wizard.update(
                step="map",
                batch_id=wizard["batch_id"] + 1,
                files=files,
                errors=errors,
            )
            st.rerun()

if wizard.get("step") == "map":
    st.divider()
    st.subheader("2. Map columns")
    st.caption(
        "Required fields are marked *. Unmapped columns are stored as extra "
        "attributes for customers and ignored for other data types."
    )

    for index, item in enumerate(wizard["files"]):
        preview = item["preview"]
        with st.expander(
            f"{_ENTITY_LABELS[item['entity_type']]} — {item['filename']}", expanded=index == 0
        ):
            st.dataframe(
                [
                    {
                        "Source column": column,
                        "Suggested RetainX field": item["mapping"].get(column, "(ignore)"),
                    }
                    for column in preview.source_columns
                ],
                use_container_width=True,
                hide_index=True,
            )
            item["mapping"] = _mapping_widgets(item, index)

    for filename, message in wizard.get("errors", []):
        st.error(f"{filename}: {message}")

    if st.button("Validate all files", type="primary", disabled=not wizard["files"]):
        results: list[dict[str, Any]] = []
        for item in wizard["files"]:
            filename = item["filename"]
            try:
                job = facade.create_import_job(
                    ctx,
                    ImportEntityType(item["entity_type"]),
                    filename,
                    item["content"],
                    item["mapping"],
                )
                report = facade.validate_import_job(ctx, job.id)
            except RetainXError as exc:
                results.append({"filename": filename, "error": str(exc)})
                continue
            results.append({"filename": filename, "report": report})
        wizard.update(step="validated", results=results)
        st.rerun()

if wizard.get("step") == "validated":
    st.divider()
    st.subheader("3. Validation results")
    st.caption(
        "Each file has its own import job. Files that pass validation can be imported together."
    )

    importable: list[dict[str, Any]] = []
    for result in wizard["results"]:
        filename = result["filename"]
        if "error" in result:
            st.error(f"{filename}: {result['error']}")
            continue

        report = result["report"]
        with st.expander(filename, expanded=report.will_fail or bool(report.invalid_rows)):
            c1, c2, c3 = st.columns(3)
            c1.metric("Total rows", report.total_rows)
            c2.metric("Valid", report.valid_rows)
            c3.metric("Invalid", report.invalid_rows)

            if report.will_fail:
                st.error(report.message or "This file cannot be imported.")
            elif report.invalid_rows:
                st.warning(
                    f"{report.invalid_rows} row(s) will be skipped; "
                    f"{report.valid_rows} will be imported."
                )
                importable.append(result)
            else:
                st.success(f"All {report.valid_rows} rows are valid and ready to import.")
                importable.append(result)

            if report.errors:
                with st.expander(f"Row errors ({report.invalid_rows})", expanded=report.will_fail):
                    st.dataframe(
                        [
                            {
                                "Row": error.row_number,
                                "Field": error.field or "",
                                "Problem": error.message,
                            }
                            for error in report.errors
                        ],
                        use_container_width=True,
                        hide_index=True,
                    )
                    if report.truncated_errors:
                        st.caption("Showing the first errors only; download the full report below.")
                    with contextlib.suppress(RetainXError):
                        st.download_button(
                            "Download full error report (CSV)",
                            data=facade.download_error_report(ctx, report.job_id),
                            file_name=f"errors_{filename}.csv",
                            mime="text/csv",
                            key=f"error_report_{report.job_id}",
                        )

    if importable:
        st.info(
            "Imports run as separate jobs. If one file fails during import, "
            "the other files will still be processed."
        )
        if st.button("Import all valid files", type="primary"):
            for result in importable:
                report = result["report"]
                try:
                    done = facade.execute_import_job(ctx, report.job_id)
                except RetainXError as exc:
                    st.error(f"{result['filename']}: {exc}")
                    continue
                if done.status is ImportJobStatus.COMPLETED:
                    st.success(f"{result['filename']}: {done.message or 'Import completed.'}")
                else:
                    st.warning(
                        f"{result['filename']}: " f"{done.message or 'Import partially completed.'}"
                    )
            st.info("See the Import Jobs page for each file’s status and data-quality profile.")
            _reset()

    if st.button("Start over"):
        _reset()
        st.rerun()
