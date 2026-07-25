"""Report library: generate the four v1.0 PDF report types and download
previously generated reports (FR-REP-01/02/03)."""

from __future__ import annotations

import streamlit as st
from auth_gate import get_facade, require_authenticated

from retainx.core.exceptions import RetainXError
from retainx.core.pagination import PageRequest
from retainx.domain.enums import ReportType, Role
from retainx.domain.read_models import CustomerFilter
from retainx.features.reports.schemas import GenerateReportRequest

st.set_page_config(page_title="RetainX — Reports", page_icon="📄", layout="wide")

facade = get_facade()
ctx = require_authenticated(facade)

st.title("📄 Reports")

_LABELS = {
    ReportType.EXECUTIVE: "Executive Summary",
    ReportType.BOARD: "Board Report",
    ReportType.CAMPAIGN: "Campaign Report",
    ReportType.CUSTOMER: "Customer Report",
}

if ctx.role is Role.READONLY:
    st.info("Report generation is available to Admin, Executive, Analyst, and Campaign Manager.")
else:
    st.subheader("Generate a report")

    report_type = st.selectbox("Report type", list(_LABELS), format_func=lambda rt: _LABELS[rt])

    campaign_id = None
    customer_id = None

    if report_type is ReportType.CAMPAIGN:
        campaigns = facade.list_campaigns(ctx, PageRequest(page=1, page_size=200))
        if not campaigns.items:
            st.info("No campaigns yet — create one on the Campaigns page first.")
        else:
            selection = st.selectbox(
                "Campaign",
                campaigns.items,
                format_func=lambda c: f"{c.name} ({c.status.value})",
            )
            campaign_id = selection.id if selection else None

    if report_type is ReportType.CUSTOMER:
        query = st.text_input("Search customer by name or external id")
        matches = facade.list_customers(
            ctx, CustomerFilter(query=query or None), PageRequest(page=1, page_size=20)
        )
        if not matches.items:
            st.info("No matching customers.")
        else:
            selection = st.selectbox(
                "Customer",
                matches.items,
                format_func=lambda c: f"{c.name} ({c.external_customer_id})",
            )
            customer_id = selection.id if selection else None

    can_generate = report_type not in (ReportType.CAMPAIGN, ReportType.CUSTOMER) or (
        campaign_id is not None or customer_id is not None
    )

    if st.button("Generate report", type="primary", disabled=not can_generate):
        try:
            report = facade.generate_report(
                ctx,
                GenerateReportRequest(
                    report_type=report_type, campaign_id=campaign_id, customer_id=customer_id
                ),
            )
            st.success(f"Generated: {report.title}")
            st.rerun()
        except RetainXError as exc:
            st.error(str(exc))

st.divider()
st.subheader("Report library")

try:
    page = facade.list_reports(ctx, PageRequest(page=1, page_size=100))
except RetainXError as exc:
    st.error(str(exc))
    st.stop()

if page.total == 0:
    st.info("No reports generated yet.")
    st.stop()

for report in page.items:
    col_body, col_action = st.columns([4, 1])
    with col_body:
        st.write(f"**{report.title}**")
        st.caption(
            f"Generated {report.created_at:%Y-%m-%d %H:%M} UTC · "
            f"data as of {report.data_as_of:%Y-%m-%d %H:%M} UTC"
        )
    with col_action:
        try:
            pdf_bytes = facade.download_report(ctx, report.id)
            st.download_button(
                "Download PDF",
                data=pdf_bytes,
                file_name=f"{report.report_type.value}_{report.id}.pdf",
                mime="application/pdf",
                key=f"dl_{report.id}",
            )
        except RetainXError as exc:
            st.caption(f"Unavailable: {exc}")

st.caption(f"{page.total} report(s)")
