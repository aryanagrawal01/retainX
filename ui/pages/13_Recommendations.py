"""Retention recommendations: batch-generate ranked actions, inspect and
act on a customer's recommendations (FR-REC). Presentation only — candidate
generation, scoring, and business-rule filtering all happen in the service
layer (ARCHITECTURE.md section 16.1).
"""

from __future__ import annotations

import streamlit as st
from auth_gate import get_facade, require_authenticated

from retainx.core.exceptions import RetainXError
from retainx.core.pagination import PageRequest
from retainx.domain.enums import Role
from retainx.domain.read_models import CustomerFilter

st.set_page_config(page_title="RetainX — Recommendations", page_icon="🎯", layout="wide")

facade = get_facade()
ctx = require_authenticated(facade)

st.title("🎯 Retention recommendations")
st.caption(
    "For each at-risk customer, ranked retention actions generated from their "
    "churn reason codes, scored by expected net value, and filtered through "
    "your business rules. Regenerating supersedes the previous batch."
)

can_run = ctx.role in (Role.ADMIN, Role.ANALYST, Role.CAMPAIGN_MANAGER)

with st.container(border=True):
    st.subheader("Generate for every at-risk customer")
    if can_run:
        if st.button("Run batch generation", type="primary"):
            try:
                with st.spinner("Scoring candidates and applying business rules…"):
                    run = facade.generate_recommendations_batch(ctx)
                st.success(
                    f"{run.customers_with_recommendations} customer(s) got recommendations "
                    f"({run.total_recommendations} total); "
                    f"{run.skipped_no_prediction} skipped (no churn prediction yet)."
                )
            except RetainXError as exc:
                st.error(str(exc))
    else:
        st.info("Generating recommendations requires admin, analyst, or campaign manager.")

st.divider()

st.subheader("Customer recommendations")
customers = facade.list_customers(ctx, CustomerFilter(), PageRequest(page=1, page_size=200))
if customers.total == 0:
    st.info("No customers yet.")
    st.stop()

options = {f"{c.name} ({c.external_customer_id})": c.id for c in customers.items}
selection = st.selectbox("Choose a customer", list(options), index=None, placeholder="Select…")
if selection is None:
    st.stop()

customer_id = options[selection]
if can_run and st.button("Generate for this customer now"):
    try:
        facade.generate_recommendations_for_customer(ctx, customer_id)
        st.success("Generated.")
        st.rerun()
    except RetainXError as exc:
        st.error(str(exc))

recs = facade.get_customer_recommendations(ctx, customer_id)
if not recs:
    st.caption("No recommendations yet. Generate above (needs a churn prediction first).")
else:
    for rec in recs:
        with st.container(border=True):
            cols = st.columns([3, 1, 1, 1])
            cols[0].markdown(f"**#{rec.rank} · {rec.action_name}**")
            cols[1].metric("Success prob.", f"{rec.success_probability:.0%}")
            cols[2].metric("Est. cost", f"${rec.estimated_cost:,.2f}")
            cols[3].metric("Net value", f"${rec.expected_value_saved:,.2f}")
            st.caption(rec.rationale)
            if rec.applied_rules:
                st.caption(
                    "Business rules applied: "
                    + ", ".join(f"{r['name']} ({r['effect']})" for r in rec.applied_rules)
                )
            st.write(f"Status: `{rec.status.value}`")

            if can_run and rec.status.value == "proposed":
                accept_col, dismiss_col, reason_col = st.columns([1, 1, 3])
                if accept_col.button("Accept", key=f"accept-{rec.id}"):
                    try:
                        facade.accept_recommendation(ctx, rec.id)
                        st.rerun()
                    except RetainXError as exc:
                        st.error(str(exc))
                reason = reason_col.text_input(
                    "Dismiss reason",
                    key=f"reason-{rec.id}",
                    label_visibility="collapsed",
                    placeholder="Reason (optional)",
                )
                if dismiss_col.button("Dismiss", key=f"dismiss-{rec.id}"):
                    try:
                        facade.dismiss_recommendation(ctx, rec.id, reason or "")
                        st.rerun()
                    except RetainXError as exc:
                        st.error(str(exc))
