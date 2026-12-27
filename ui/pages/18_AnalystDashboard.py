"""Analyst Dashboard (FR-DASH-02): cohort explorer, segment analytics, model
performance, data quality, and a drill-down export. Presentation only — every
panel is a direct read of an already-stored computation from an earlier
milestone (customers, segmentation, model registry, data profiling).
"""

from __future__ import annotations

import streamlit as st
from auth_gate import get_facade, require_authenticated

from retainx.core.exceptions import RetainXError
from retainx.core.pagination import PageRequest
from retainx.domain.enums import CustomerStatus, SegmentScheme
from retainx.domain.read_models import CustomerFilter

st.set_page_config(page_title="RetainX — Analyst Dashboard", page_icon="🔬", layout="wide")

facade = get_facade()
ctx = require_authenticated(facade)

st.title("🔬 Analyst Dashboard")
st.caption("Cohort explorer, segment analytics, model performance, and data quality.")

st.subheader("Cohort explorer")
cohort_cols = st.columns(3)
query = cohort_cols[0].text_input("Search name, email, or ID", placeholder="Search…")
status_choice = cohort_cols[1].selectbox(
    "Status", ["All", *[s.value for s in CustomerStatus]], format_func=lambda v: v.title()
)
region = cohort_cols[2].text_input("Region")
cohort_filter = CustomerFilter(
    query=query or None,
    status=None if status_choice == "All" else CustomerStatus(status_choice),
    region=region or None,
)
cohort = facade.list_customers(ctx, cohort_filter, PageRequest(page=1, page_size=200))
st.metric("Customers matching cohort", cohort.total)
if cohort.items:
    rows = [
        {
            "Name": c.name,
            "External ID": c.external_customer_id,
            "Region": c.region or "",
            "Product": c.product or "",
            "MRR": float(c.mrr),
            "Status": c.status.value,
        }
        for c in cohort.items
    ]
    st.dataframe(rows, use_container_width=True, hide_index=True)
    csv = "Name,External ID,Region,Product,MRR,Status\n" + "\n".join(
        f"{r['Name']},{r['External ID']},{r['Region']},{r['Product']},{r['MRR']},{r['Status']}"
        for r in rows
    )
    st.download_button("Export cohort as CSV", csv, file_name="cohort_export.csv")

st.divider()

seg_col, model_col = st.columns(2)
with seg_col:
    st.subheader("Segment analytics")
    scheme_choice = st.selectbox("Scheme", list(SegmentScheme), format_func=lambda s: s.value)
    stats = facade.get_segment_stats(ctx, scheme_choice)
    if stats.segments:
        st.metric("Total customers", stats.total_customers)
        st.dataframe(
            [
                {
                    "Segment": s.name,
                    "Customers": s.customer_count,
                    "Description": s.description or "",
                }
                for s in stats.segments
            ],
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.caption("No segments computed yet for this scheme.")

with model_col:
    st.subheader("Model performance")
    models = facade.list_models(ctx)
    if models:
        st.dataframe(
            [
                {
                    "Version": m.version,
                    "Algorithm": m.algorithm,
                    "Production": "✓" if m.is_production else "",
                    "ROC-AUC": f"{m.metrics.roc_auc:.3f}",
                    "PR-AUC": f"{m.metrics.pr_auc:.3f}",
                    "Quality gate": "✓" if m.metrics.passed_quality_gate else "✗",
                }
                for m in models
            ],
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.caption("No models trained yet.")

st.divider()

st.subheader("Data quality")
jobs = facade.list_import_jobs(ctx, PageRequest(page=1, page_size=10))
profile = None
for job in jobs.items:
    try:
        profile = facade.get_data_profile(ctx, job.id)
        break
    except RetainXError:
        continue
if profile is not None:
    st.json(profile.profile, expanded=False)
else:
    st.caption("No data profile available yet — import a file to generate one.")
