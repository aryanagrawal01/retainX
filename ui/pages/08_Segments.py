"""Customer segmentation: run RFM / value / behavioral schemes and view the
segment breakdown and a customer's memberships (FR-SEG). Presentation only.
"""

from __future__ import annotations

import streamlit as st
from auth_gate import get_facade, require_authenticated

from retainx.core.exceptions import RetainXError
from retainx.core.pagination import PageRequest
from retainx.domain.enums import Role, SegmentScheme
from retainx.domain.read_models import CustomerFilter

st.set_page_config(page_title="RetainX — Segments", page_icon="🧩", layout="wide")

facade = get_facade()
ctx = require_authenticated(facade)

st.title("🧩 Customer segments")
st.caption(
    "Three independent schemes, each computed from the latest feature snapshot: "
    "RFM behaviour, value tier, and a behavioral K-Means clustering. A customer "
    "belongs to one segment per scheme."
)

can_run = ctx.role in (Role.ADMIN, Role.ANALYST)

_SCHEMES = [
    (SegmentScheme.RFM, "RFM", facade.run_rfm_segmentation),
    (SegmentScheme.VALUE, "Value tiers", facade.run_value_segmentation),
    (SegmentScheme.BEHAVIORAL, "Behavioral clusters", facade.run_behavioral_segmentation),
]

tabs = st.tabs([label for _scheme, label, _run in _SCHEMES])
for tab, (scheme, label, run_fn) in zip(tabs, _SCHEMES, strict=True):
    with tab:
        if can_run and st.button(f"Run {label}", type="primary", key=f"run_{scheme.value}"):
            try:
                result = run_fn(ctx)
                st.success(
                    f"Assigned {result.customers_assigned} customer(s) across "
                    f"{result.segments} segment(s)."
                )
            except RetainXError as exc:
                st.error(str(exc))
        elif not can_run:
            st.info("Running segmentation requires admin or analyst.")

        stats = facade.get_segment_stats(ctx, scheme)
        if stats.total_customers == 0:
            st.caption("No segments yet. Run this scheme (compute features first if needed).")
            continue

        st.dataframe(
            [
                {
                    "Segment": s.name,
                    "Customers": s.customer_count,
                    "Share": (
                        f"{s.customer_count / stats.total_customers * 100:.0f}%"
                        if stats.total_customers
                        else "—"
                    ),
                    "Description": s.description or "",
                }
                for s in stats.segments
            ],
            use_container_width=True,
            hide_index=True,
        )
        st.bar_chart({s.name: s.customer_count for s in stats.segments})

st.divider()

# --- Per-customer memberships ------------------------------------------------

st.subheader("Customer segments")
customers = facade.list_customers(ctx, CustomerFilter(), PageRequest(page=1, page_size=100))
if customers.total == 0:
    st.info("No customers yet.")
    st.stop()

options = {f"{c.name} ({c.external_customer_id})": c.id for c in customers.items}
selection = st.selectbox("Choose a customer", list(options), index=None, placeholder="Select…")
if selection is not None:
    try:
        result = facade.get_customer_segments(ctx, options[selection])
    except RetainXError as exc:
        st.error(str(exc))
    else:
        if not result.segments:
            st.caption("This customer has not been segmented yet.")
        for segment in result.segments:
            st.write(
                f"**{segment.scheme.value.title()}:** {segment.name}"
                + (f" — {segment.description}" if segment.description else "")
            )
