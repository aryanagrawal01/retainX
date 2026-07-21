"""Customer health: run scoring, view the band distribution, and inspect a
customer's score, pillar breakdown, and trend (FR-CH). Presentation only.
"""

from __future__ import annotations

import streamlit as st
from auth_gate import get_facade, require_authenticated

from retainx.core.exceptions import RetainXError
from retainx.core.pagination import PageRequest
from retainx.domain.enums import Role
from retainx.domain.read_models import CustomerFilter

st.set_page_config(page_title="RetainX — Health", page_icon="❤️", layout="wide")

facade = get_facade()
ctx = require_authenticated(facade)

st.title("❤️ Customer health")
st.caption(
    "A 0–100 composite of nine weighted pillars, computed from the latest "
    "feature snapshot per customer. Tune weights and band thresholds on the "
    "Settings page."
)

_BAND_LABEL = {
    "healthy": "🟢 Healthy",
    "warning": "🟡 Warning",
    "high_risk": "🟠 High risk",
    "critical": "🔴 Critical",
}
_BAND_ORDER = ["healthy", "warning", "high_risk", "critical"]

# --- Run + distribution ------------------------------------------------------

distribution = facade.get_health_distribution(ctx)
left, right = st.columns([2, 1])
left.metric(
    "Last scored",
    f"{distribution.computed_at:%Y-%m-%d %H:%M} UTC" if distribution.computed_at else "Never",
)
if ctx.role in (Role.ADMIN, Role.ANALYST):
    if right.button("Run health scoring", type="primary"):
        try:
            result = facade.run_health_scoring(ctx)
            msg = f"Scored {result.customers_scored} customer(s)."
            if result.customers_without_features:
                msg += (
                    f" {result.customers_without_features} skipped (no features — "
                    "run feature engineering first)."
                )
            st.success(msg)
        except RetainXError as exc:
            st.error(str(exc))
else:
    right.info("Running health scoring requires admin or analyst.")

if distribution.total == 0:
    st.info("No health scores yet. Run scoring above (compute features first if needed).")
    st.stop()

st.subheader("Health distribution")
cols = st.columns(len(_BAND_ORDER))
for col, band in zip(cols, _BAND_ORDER, strict=True):
    col.metric(_BAND_LABEL[band], distribution.by_band.get(band, 0))
st.bar_chart({b: distribution.by_band.get(b, 0) for b in _BAND_ORDER})

st.divider()

# --- Per-customer ------------------------------------------------------------

st.subheader("Customer health detail")
customers = facade.list_customers(ctx, CustomerFilter(), PageRequest(page=1, page_size=100))
options = {f"{c.name} ({c.external_customer_id})": c.id for c in customers.items}
selection = st.selectbox("Choose a customer", list(options), index=None, placeholder="Select…")
if selection is not None:
    customer_id = options[selection]
    try:
        health = facade.get_customer_health(ctx, customer_id)
    except RetainXError:
        st.warning("No health score for this customer yet.")
    else:
        c1, c2 = st.columns(2)
        c1.metric("Health score", f"{health.score:.1f} / 100")
        c2.metric("Band", _BAND_LABEL.get(health.band.value, health.band.value))

        st.markdown("**Pillar breakdown**")
        st.dataframe(
            [
                {"Pillar": pillar.replace("_", " ").title(), "Score": value}
                for pillar, value in health.pillar_breakdown.items()
            ],
            use_container_width=True,
            hide_index=True,
        )

        history = facade.get_health_history(ctx, customer_id)
        if len(history) > 1:
            st.markdown("**Health trend**")
            ordered = list(reversed(history))
            st.line_chart(
                {"score": [p.score for p in ordered]},
                x=None,
            )
