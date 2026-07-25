"""Executive Dashboard (FR-DASH-01): revenue at risk, churn trend, health
distribution, top root causes, active campaign ROI, recommended focus areas.
Presentation only — every panel is a direct read of an already-stored
computation from an earlier milestone (revenue risk, churn, health, root
cause, campaigns); nothing here derives a new metric.
"""

from __future__ import annotations

import streamlit as st
from auth_gate import get_facade, require_authenticated

from retainx.core.pagination import PageRequest
from retainx.domain.enums import CampaignStatus

st.set_page_config(page_title="RetainX — Executive Dashboard", page_icon="🧭", layout="wide")

facade = get_facade()
ctx = require_authenticated(facade)

st.title("🧭 Executive Dashboard")
st.caption("Org-wide business health, at a glance.")

latest_risk = facade.get_latest_revenue_risk(ctx)
if latest_risk is None:
    st.info(
        "No revenue-at-risk snapshot yet — compute one from the Revenue at "
        "Risk page after scoring customers for churn."
    )
    st.stop()

top_cols = st.columns(4)
top_cols[0].metric("MRR at risk", f"${latest_risk.mrr_at_risk:,.0f}")
top_cols[1].metric("ARR at risk", f"${latest_risk.arr_at_risk:,.0f}")

summary = facade.get_prediction_summary(ctx)
top_cols[2].metric("High-risk customers", summary.high_risk_count)
top_cols[3].metric("Mean churn probability", f"{summary.mean_probability:.0%}")

st.divider()

trend_col, health_col = st.columns(2)
with trend_col:
    st.subheader("Revenue-at-risk trend")
    trend = facade.get_revenue_risk_trend(ctx, window_days=90)
    if trend:
        st.line_chart({p.computed_at: p.mrr_at_risk for p in trend})
    else:
        st.caption("Not enough history yet.")

with health_col:
    st.subheader("Health distribution")
    distribution = facade.get_health_distribution(ctx)
    if distribution.total:
        st.bar_chart(distribution.by_band)
    else:
        st.caption("No health scores computed yet.")

st.divider()

drivers_col, campaigns_col = st.columns(2)
with drivers_col:
    st.subheader("Top root causes")
    drivers = facade.get_org_drivers(ctx)
    if drivers:
        st.dataframe(
            [
                {"Driver": d.label, "Customers": d.customer_count, "Share": f"{d.share:.0%}"}
                for d in drivers[:10]
            ],
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.caption("No churn predictions with reason codes yet.")

with campaigns_col:
    st.subheader("Active campaign ROI")
    active = facade.list_campaigns(
        ctx, PageRequest(page=1, page_size=50), status=CampaignStatus.ACTIVE
    )
    if active.total:
        rows = []
        for campaign in active.items:
            perf = facade.get_campaign_performance(ctx, campaign.id)
            rows.append(
                {
                    "Campaign": campaign.name,
                    "Members": campaign.member_count,
                    "Retention lift": (
                        f"{perf.retention_lift:+.1%}" if perf.retention_lift is not None else "—"
                    ),
                    "ROI": f"{perf.realized_roi:.1%}" if perf.realized_roi is not None else "—",
                }
            )
        st.dataframe(rows, use_container_width=True, hide_index=True)
    else:
        st.caption("No active campaigns.")

st.divider()

st.subheader("Recommended focus areas")
st.caption("Customers with the most dollars at risk — start here.")
queue = facade.get_revenue_at_risk_queue(ctx, limit=10)
if queue:
    st.dataframe(
        [
            {
                "Customer": q.name,
                "MRR at risk": f"${q.mrr_at_risk:,.2f}",
                "Churn probability": f"{q.probability:.0%}",
                "Risk band": q.risk_band.value.title(),
            }
            for q in queue
        ],
        use_container_width=True,
        hide_index=True,
    )
else:
    st.caption("No at-risk customers yet.")
