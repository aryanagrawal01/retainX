"""System Health panel (Admin only): operational counters aggregated over a
rolling window (ARCHITECTURE.md section 24)."""

from __future__ import annotations

import streamlit as st
from auth_gate import get_facade, require_authenticated

from retainx.core.exceptions import RetainXError
from retainx.domain.enums import Role

st.set_page_config(page_title="RetainX — System Health", page_icon="🩺", layout="wide")

facade = get_facade()
ctx = require_authenticated(facade)

st.title("🩺 System Health")

if ctx.role is not Role.ADMIN:
    st.info("The System Health panel is available to organization admins only.")
    st.stop()

window_days = st.selectbox("Window", [1, 7, 30, 90], index=1)

try:
    health = facade.get_system_health(ctx, window_days)
except RetainXError as exc:
    st.error(str(exc))
    st.stop()

if not health.counters:
    st.info(f"No operational events recorded in the last {window_days} day(s).")
    st.stop()

cols = st.columns(min(4, len(health.counters)))
for i, counter in enumerate(health.counters):
    with cols[i % len(cols)]:
        st.metric(counter.metric_name.replace("_", " ").title(), counter.count)
        if counter.average is not None and counter.average != 1.0:
            st.caption(f"avg {counter.average:,.2f} · total {counter.total:,.2f}")

st.divider()
st.dataframe(
    [
        {
            "Metric": counter.metric_name,
            "Count": counter.count,
            "Total": counter.total,
            "Average": counter.average,
        }
        for counter in health.counters
    ],
    use_container_width=True,
    hide_index=True,
)
st.caption(f"Aggregated over the last {window_days} day(s).")
