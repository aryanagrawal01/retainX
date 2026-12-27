"""Customer lifetime value: train/promote a CLV model, run batch prediction,
and browse the retention-value ranking (FR-CLV). Presentation only — all
prediction/training happens in the service layer.
"""

from __future__ import annotations

import streamlit as st
from auth_gate import get_facade, require_authenticated

from retainx.core.exceptions import RetainXError
from retainx.domain.enums import Role
from retainx.features.clv.schemas import ClvTrainRequest

st.set_page_config(page_title="RetainX — CLV", page_icon="💰", layout="wide")

facade = get_facade()
ctx = require_authenticated(facade)

st.title("💰 Customer lifetime value")
st.caption(
    "A gradient-boosted regressor predicts 12-month forward revenue from the same "
    "feature registry churn uses; customers without a compatible production model "
    "fall back to the always-available heuristic (mrr × expected lifespan × margin). "
    "Retention value — CLV × churn probability — is the ranking currency."
)

can_run = ctx.role in (Role.ADMIN, Role.ANALYST)

# --- Train --------------------------------------------------------------------

with st.container(border=True):
    st.subheader("Train a new CLV model")
    seed = st.number_input("Random seed", min_value=0, value=42, step=1)
    if can_run:
        if st.button("Train CLV model", type="primary"):
            try:
                with st.spinner("Assembling forward-revenue dataset and training…"):
                    model = facade.train_clv_model(ctx, ClvTrainRequest(seed=int(seed)))
                st.success(
                    f"Trained v{model.version} ({model.algorithm}); "
                    f"holdout R² {model.metrics.r2:.3f}, RMSE {model.metrics.rmse:.2f}. "
                    "Promote it below to serve model-based predictions."
                )
            except RetainXError as exc:
                st.error(str(exc))
    else:
        st.info("Training a model requires admin or analyst.")

st.divider()

# --- Registry -------------------------------------------------------------

st.subheader("CLV model registry")
models = facade.list_clv_models(ctx)
if models:
    production = next((m for m in models if m.is_production), None)
    if production is not None:
        st.success(f"⭐ Production model: v{production.version} ({production.algorithm})")
    st.dataframe(
        [
            {
                "": "⭐" if m.is_production else "",
                "Version": m.version,
                "Algorithm": m.algorithm,
                "Status": m.status.value,
                "Rows": m.training_rows,
                "Trained": m.trained_at.strftime("%Y-%m-%d %H:%M"),
            }
            for m in models
        ],
        use_container_width=True,
        hide_index=True,
    )
    if can_run:
        staged = [m for m in models if not m.is_production]
        if staged:
            labels = {f"v{m.version} ({m.algorithm})": m for m in staged}
            choice = st.selectbox("Promote a version", list(labels))
            if st.button(f"Promote {choice} to production"):
                try:
                    facade.promote_clv_model(ctx, labels[choice].id)
                    st.success("Promoted.")
                    st.rerun()
                except RetainXError as exc:
                    st.error(str(exc))
else:
    st.info("No CLV models trained yet — the heuristic fallback serves predictions until one is.")

st.divider()

# --- Run batch prediction ------------------------------------------------------

with st.container(border=True):
    st.subheader("Predict CLV for every customer")
    st.caption("Reads each customer's latest churn prediction — run churn scoring first.")
    if can_run:
        if st.button("Run CLV prediction", type="primary"):
            try:
                with st.spinner("Scoring…"):
                    run = facade.predict_all_clv(ctx)
                st.success(
                    f"Scored {run.customers_scored} customer(s): "
                    f"{run.scored_with_model} with the model, "
                    f"{run.scored_with_heuristic} with the heuristic fallback."
                )
            except RetainXError as exc:
                st.error(str(exc))
    else:
        st.info("Running prediction requires admin or analyst.")

st.divider()

# --- Ranking ---------------------------------------------------------------

st.subheader("Retention-value ranking")
top = facade.get_top_clv_customers(ctx, limit=20)
if not top:
    st.info("No CLV predictions yet. Run prediction above.")
else:
    st.dataframe(
        [
            {
                "Customer": row.name,
                "External ID": row.external_customer_id,
                "Retention value": f"${row.retention_value:,.2f}",
                "12-month revenue": f"${row.expected_revenue_12m:,.2f}",
                "Method": row.method,
            }
            for row in top
        ],
        use_container_width=True,
        hide_index=True,
    )
