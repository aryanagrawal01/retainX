"""Import jobs list with per-job data-quality profile (FR-IMP-04, FR-IMP-07)."""

from __future__ import annotations

import contextlib
from uuid import UUID

import streamlit as st
from auth_gate import get_facade, require_authenticated

from retainx.core.exceptions import RetainXError
from retainx.core.pagination import PageRequest
from retainx.domain.enums import Role

st.set_page_config(page_title="RetainX — Import Jobs", page_icon="🗂️", layout="wide")

facade = get_facade()
ctx = require_authenticated(facade)

st.title("🗂️ Import jobs")

if ctx.role not in (Role.ADMIN, Role.ANALYST):
    st.info("Import jobs are available to admins and analysts.")
    st.stop()

_STATUS_ICON = {
    "completed": "✅",
    "partially_completed": "⚠️",
    "failed": "❌",
    "pending": "🕓",
    "validating": "🔎",
    "importing": "⏳",
}


def _render_profile(job_id: UUID) -> None:
    try:
        profile = facade.get_data_profile(ctx, job_id).profile
    except RetainXError:
        st.caption("No data profile available for this job.")
        return

    health = profile.get("health_score")
    st.metric("Data health score", f"{health} / 100" if health is not None else "—")
    for issue in profile.get("health_issues", []):
        st.write(f"- {issue}")

    drift = profile.get("drift")
    if drift:
        delta = drift.get("row_count_delta")
        st.caption(
            f"Drift vs. previous import: row count changed by {delta:+d} "
            f"(baseline {drift.get('baseline_row_count')})."
        )

    columns = profile.get("columns", [])
    if columns:
        st.dataframe(
            [
                {
                    "Column": c["name"],
                    "Type": c["inferred_type"],
                    "Null %": round(c["null_rate"] * 100, 1),
                    "Distinct": c["distinct_count"],
                    "Min": c.get("minimum"),
                    "Max": c.get("maximum"),
                    "Mean": c.get("mean"),
                    "Outliers": c.get("outlier_count"),
                }
                for c in columns
            ],
            use_container_width=True,
            hide_index=True,
        )


page = facade.list_import_jobs(ctx, PageRequest(page=1, page_size=50))
if page.total == 0:
    st.info("No import jobs yet. Head to the Import page to upload customer data.")
    st.stop()

for job in page.items:
    icon = _STATUS_ICON.get(job.status.value, "•")
    header = (
        f"{icon} {job.file_name} — {job.entity_type.value} "
        f"({job.status.value.replace('_', ' ')})"
    )
    with st.expander(header):
        c1, c2, c3 = st.columns(3)
        c1.metric("Total rows", job.total_rows if job.total_rows is not None else "—")
        c2.metric("Valid", job.valid_rows if job.valid_rows is not None else "—")
        c3.metric("Invalid", job.invalid_rows if job.invalid_rows is not None else "—")
        if job.message:
            st.caption(job.message)
        st.caption(f"Created {job.created_at:%Y-%m-%d %H:%M} UTC")
        if job.has_error_report:
            with contextlib.suppress(RetainXError):
                st.download_button(
                    "Download error report (CSV)",
                    data=facade.download_error_report(ctx, job.id),
                    file_name=f"errors_{job.id}.csv",
                    mime="text/csv",
                    key=f"err_{job.id}",
                )
        st.markdown("**Data quality profile**")
        _render_profile(job.id)

st.caption(f"{page.total} job(s)")
