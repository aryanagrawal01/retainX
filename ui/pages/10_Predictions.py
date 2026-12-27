"""Churn predictions: run batch scoring, view the org-level risk dashboard,
and inspect a customer's latest prediction + history (FR-CP-02, FR-DASH).
Presentation only — all scoring/inference happens in the service layer.
"""

from __future__ import annotations

import streamlit as st
from auth_gate import get_facade, require_authenticated

from retainx.core.exceptions import NoProductionModelError, RetainXError
from retainx.core.pagination import PageRequest
from retainx.domain.enums import RiskBand, Role
from retainx.domain.read_models import CustomerFilter

st.set_page_config(page_title="RetainX — Predictions", page_icon="🎯", layout="wide")

facade = get_facade()
ctx = require_authenticated(facade)

st.title("🎯 Churn predictions")
st.caption(
    "The production model scores every customer from their latest feature "
    "snapshot — features are never recomputed here. Predictions are versioned "
    "and kept as history; re-running only rescores customers with newer data."
)

can_run = ctx.role in (Role.ADMIN, Role.ANALYST)

_BAND_ICON = {
    RiskBand.CRITICAL: "🔴",
    RiskBand.HIGH: "🟠",
    RiskBand.MEDIUM: "🟡",
    RiskBand.LOW: "🟢",
}

# --- Run batch scoring -------------------------------------------------------

with st.container(border=True):
    st.subheader("Score all customers")
    if can_run:
        if st.button("Run batch scoring", type="primary"):
            try:
                with st.spinner("Scoring customers with the production model…"):
                    run = facade.score_all_customers(ctx)
                st.success(
                    f"Model v{run.model_version} scored {run.customers_scored} customer(s); "
                    f"{run.skipped_unchanged} unchanged, "
                    f"{run.skipped_incompatible} incompatible feature set(s)."
                )
            except NoProductionModelError:
                st.error(
                    "No production model is serving predictions yet. Train and "
                    "promote a churn model on the Models page first."
                )
            except RetainXError as exc:
                st.error(str(exc))
    else:
        st.info("Running scoring requires admin or analyst.")

# --- Dashboard ---------------------------------------------------------------

summary = facade.get_prediction_summary(ctx)

if summary.serving_model is None:
    st.warning("No production model. Promote a model on the Models page to enable scoring.")
elif summary.total_customers_scored == 0:
    sm = summary.serving_model
    st.info(f"Production model v{sm.version} ({sm.algorithm}) is ready — run scoring above.")
else:
    sm = summary.serving_model
    st.divider()
    st.subheader("Organization risk overview")
    cols = st.columns(4)
    cols[0].metric("Customers scored", summary.total_customers_scored)
    cols[1].metric("High / critical risk", summary.high_risk_count)
    cols[2].metric("Mean churn probability", f"{summary.mean_probability:.1%}")
    cols[3].metric(
        "Serving model",
        f"v{sm.version}",
        help=f"{sm.algorithm}, feature set {sm.feature_set_version}, ROC-AUC {sm.roc_auc:.3f}",
    )
    if summary.last_run_at is not None:
        st.caption(f"Last scored {summary.last_run_at:%Y-%m-%d %H:%M}")

    st.markdown("**Risk band distribution**")
    st.bar_chart(summary.by_band)

    st.markdown("**Highest-risk customers**")
    st.dataframe(
        [
            {
                "": _BAND_ICON.get(c.risk_band, ""),
                "Customer": c.name,
                "External ID": c.external_customer_id,
                "Churn probability": f"{c.probability:.1%}",
                "Risk band": c.risk_band.value,
                "Predicted": c.predicted_at.strftime("%Y-%m-%d %H:%M"),
            }
            for c in summary.at_risk
        ],
        use_container_width=True,
        hide_index=True,
    )

st.divider()

# --- Per-customer view -------------------------------------------------------

st.subheader("Customer prediction")
customers = facade.list_customers(ctx, CustomerFilter(), PageRequest(page=1, page_size=200))
if customers.total == 0:
    st.info("No customers yet.")
    st.stop()

options = {f"{c.name} ({c.external_customer_id})": c.id for c in customers.items}
selection = st.selectbox("Choose a customer", list(options), index=None, placeholder="Select…")
if selection is None:
    st.stop()

customer_id = options[selection]
if can_run and st.button("Score this customer now"):
    try:
        facade.score_customer(ctx, customer_id)
        st.success("Scored.")
    except RetainXError as exc:
        st.error(str(exc))

latest = facade.get_latest_prediction(ctx, customer_id)
if latest is None:
    st.caption("This customer has no prediction yet. Run scoring above.")
else:
    cols = st.columns(4)
    cols[0].metric("Churn probability", f"{latest.probability:.1%}")
    cols[1].metric("Risk band", f"{_BAND_ICON.get(latest.risk_band, '')} {latest.risk_band.value}")
    cols[2].metric("Predicted class", "will churn" if latest.predicted_churn else "will stay")
    cols[3].metric("Model", f"v{latest.model_version}")
    st.caption(
        f"Feature set {latest.feature_set_version} · "
        f"predicted {latest.predicted_at:%Y-%m-%d %H:%M} · "
        f"latest of {len(facade.get_prediction_history(ctx, customer_id))} prediction(s)"
    )

    root_cause = facade.get_customer_root_cause(ctx, customer_id)
    if root_cause is not None and root_cause.causes:
        st.markdown(f"**Why? (confidence {root_cause.confidence:.0%})**")
        for cause in root_cause.causes:
            st.write(f"- **{cause.label}** — driven by `{cause.top_feature}`")

    history = facade.get_prediction_history(ctx, customer_id)
    if len(history) > 1:
        st.markdown("**Prediction history**")
        st.dataframe(
            [
                {
                    "Predicted": p.predicted_at.strftime("%Y-%m-%d %H:%M"),
                    "Probability": f"{p.probability:.1%}",
                    "Risk band": p.risk_band.value,
                    "Class": "churn" if p.predicted_churn else "stay",
                    "Model": f"v{p.model_version}",
                    "Feature set": p.feature_set_version,
                }
                for p in history
            ],
            use_container_width=True,
            hide_index=True,
        )
