"""Revenue at risk: MRR/ARR exposure, dimensional breakdowns, trend, and the
dollar-ranked at-risk queue (FR-RAR). Presentation only — computation happens
in the service layer, reading each customer's latest churn prediction.
"""

from __future__ import annotations

import streamlit as st
from auth_gate import get_facade, require_authenticated

from retainx.core.exceptions import RetainXError
from retainx.domain.enums import Role

st.set_page_config(page_title="RetainX — Revenue at Risk", page_icon="📉", layout="wide")

facade = get_facade()
ctx = require_authenticated(facade)

st.title("📉 Revenue at risk")
st.caption(
    "MRR at risk = Σ(customer MRR × latest churn probability), summed over every "
    "customer with a churn prediction. Recompute after every scoring run to keep "
    "the trend current."
)

can_run = ctx.role in (Role.ADMIN, Role.ANALYST)

with st.container(border=True):
    st.subheader("Compute a snapshot")
    if can_run:
        if st.button("Compute revenue-at-risk snapshot", type="primary"):
            try:
                snapshot = facade.compute_revenue_risk_snapshot(ctx)
                st.success(
                    f"MRR at risk ${snapshot.mrr_at_risk:,.2f} · "
                    f"ARR at risk ${snapshot.arr_at_risk:,.2f}"
                )
            except RetainXError as exc:
                st.error(str(exc))
    else:
        st.info("Computing a snapshot requires admin or analyst.")

st.divider()

latest = facade.get_latest_revenue_risk(ctx)
if latest is None:
    st.info("No revenue-at-risk snapshot yet. Compute one above.")
    st.stop()

st.subheader("Current exposure")
cols = st.columns(3)
cols[0].metric("MRR at risk", f"${latest.mrr_at_risk:,.2f}")
cols[1].metric("ARR at risk", f"${latest.arr_at_risk:,.2f}")
cols[2].metric("Computed", latest.computed_at.strftime("%Y-%m-%d %H:%M"))

st.markdown("**Breakdown by risk band**")
band_breakdown = facade.get_revenue_risk_breakdown(ctx, "band")
if band_breakdown:
    st.bar_chart(band_breakdown)

left, right = st.columns(2)
with left:
    st.markdown("**By region**")
    region_breakdown = facade.get_revenue_risk_breakdown(ctx, "region")
    if region_breakdown:
        st.bar_chart(region_breakdown)
    else:
        st.caption("No region data.")
with right:
    st.markdown("**By segment (RFM)**")
    segment_breakdown = facade.get_revenue_risk_breakdown(ctx, "segment")
    if segment_breakdown:
        st.bar_chart(segment_breakdown)
    else:
        st.caption("No segment data. Run RFM segmentation first.")

st.divider()

st.subheader("Trend (last 90 days)")
trend = facade.get_revenue_risk_trend(ctx, window_days=90)
if len(trend) > 1:
    st.line_chart({"MRR at risk": {p.computed_at: p.mrr_at_risk for p in trend}})
else:
    st.caption("Not enough history yet — compute a few more snapshots over time.")

st.divider()

st.subheader("At-risk queue (sorted by dollars at risk)")
queue = facade.get_revenue_at_risk_queue(ctx, limit=20)
if not queue:
    st.info("No at-risk customers yet.")
else:
    st.dataframe(
        [
            {
                "Customer": row.name,
                "External ID": row.external_customer_id,
                "MRR": f"${row.mrr:,.2f}",
                "Churn probability": f"{row.probability:.1%}",
                "MRR at risk": f"${row.mrr_at_risk:,.2f}",
                "Risk band": row.risk_band.value,
            }
            for row in queue
        ],
        use_container_width=True,
        hide_index=True,
    )
