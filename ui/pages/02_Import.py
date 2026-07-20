"""Customer data import wizard: upload -> map columns -> validate -> import.

Presentation only; every step calls the application facade. Wizard state is
held in ``st.session_state`` so the multi-step flow survives reruns.
"""

from __future__ import annotations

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
    st.session_state[_STATE] = {"step": "upload"}
wizard = st.session_state[_STATE]


def _reset() -> None:
    st.session_state[_STATE] = {"step": "upload"}


# --- Step 1: upload ----------------------------------------------------------

st.subheader("1. Choose a file")
entity_label = st.selectbox(
    "What are you importing?",
    [e.value for e in ImportEntityType],
    format_func=lambda v: v.replace("_", " ").title(),
)
entity_type = ImportEntityType(entity_label)
uploaded = st.file_uploader("CSV or Excel file", type=["csv", "xlsx", "xls"])

if uploaded is not None and st.button("Preview & map columns", type="primary"):
    try:
        content = uploaded.getvalue()
        preview = facade.preview_import(ctx, entity_type, uploaded.name, content)
        wizard.update(
            step="map",
            entity_type=entity_type.value,
            filename=uploaded.name,
            content=content,
            preview=preview,
            mapping=dict(preview.suggested_mapping),
        )
        st.rerun()
    except RetainXError as exc:
        st.error(str(exc))

# --- Step 2: map columns -----------------------------------------------------

if wizard.get("step") in ("map", "validated") and "preview" in wizard:
    preview = wizard["preview"]
    st.divider()
    st.subheader("2. Map columns")
    st.caption(
        "Match each source column to a RetainX field. Required fields are marked *. "
        "Unmapped columns are stored as extra attributes for customers, ignored otherwise."
    )

    field_options = ["(ignore)"] + [f.name for f in preview.canonical_fields]
    labels = {f.name: f"{f.label}{' *' if f.required else ''}" for f in preview.canonical_fields}
    labels["(ignore)"] = "(ignore)"

    mapping: dict[str, str] = {}
    for column in preview.source_columns:
        current = wizard["mapping"].get(column, "(ignore)")
        index = field_options.index(current) if current in field_options else 0
        chosen = st.selectbox(
            f"Source column: **{column}**",
            field_options,
            index=index,
            format_func=lambda v: labels[v],
            key=f"map_{column}",
        )
        if chosen != "(ignore)":
            mapping[column] = chosen
    wizard["mapping"] = mapping

    if st.button("Validate", type="primary"):
        try:
            job = facade.create_import_job(
                ctx,
                ImportEntityType(wizard["entity_type"]),
                wizard["filename"],
                wizard["content"],
                mapping,
            )
            report = facade.validate_import_job(ctx, job.id)
            wizard.update(step="validated", job_id=str(job.id), report=report)
            st.rerun()
        except RetainXError as exc:
            st.error(str(exc))

# --- Step 3: validation results ---------------------------------------------

if wizard.get("step") == "validated" and "report" in wizard:
    report = wizard["report"]
    st.divider()
    st.subheader("3. Validation results")

    c1, c2, c3 = st.columns(3)
    c1.metric("Total rows", report.total_rows)
    c2.metric("Valid", report.valid_rows)
    c3.metric("Invalid", report.invalid_rows)

    if report.will_fail:
        st.error(report.message or "This file cannot be imported.")
    elif report.invalid_rows:
        st.warning(
            f"{report.invalid_rows} row(s) will be skipped; {report.valid_rows} will be imported."
        )
    else:
        st.success(f"All {report.valid_rows} rows are valid and ready to import.")

    if report.errors:
        with st.expander(f"Row errors ({report.invalid_rows})", expanded=report.will_fail):
            st.dataframe(
                [
                    {"Row": e.row_number, "Field": e.field or "", "Problem": e.message}
                    for e in report.errors
                ],
                use_container_width=True,
                hide_index=True,
            )
            if report.truncated_errors:
                st.caption("Showing the first errors only; download the full report below.")
            try:
                csv_bytes = facade.download_error_report(ctx, report.job_id)
                st.download_button(
                    "Download full error report (CSV)",
                    data=csv_bytes,
                    file_name="import_errors.csv",
                    mime="text/csv",
                )
            except RetainXError:
                pass

    left, right = st.columns(2)
    if not report.will_fail and left.button("Import valid rows", type="primary"):
        try:
            done = facade.execute_import_job(ctx, report.job_id)
            if done.status is ImportJobStatus.COMPLETED:
                st.success(done.message or "Import completed.")
            else:
                st.warning(done.message or "Import partially completed.")
            st.info("See the Import Jobs page for the data-quality profile.")
            _reset()
        except RetainXError as exc:
            st.error(str(exc))
    if right.button("Start over"):
        _reset()
        st.rerun()
