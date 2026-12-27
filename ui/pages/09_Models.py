"""Churn model training & registry: train a model, review the training history
with metrics, see the production ("best") model, and promote a version (FR-CP).
Presentation only — scoring/inference is a later milestone.
"""

from __future__ import annotations

import streamlit as st
from auth_gate import get_facade, require_authenticated

from retainx.core.exceptions import RetainXError
from retainx.domain.enums import Role
from retainx.features.churn.schemas import SUPPORTED_HORIZONS, TrainRequest

st.set_page_config(page_title="RetainX — Models", page_icon="🤖", layout="wide")

facade = get_facade()
ctx = require_authenticated(facade)

st.title("🤖 Churn models")
st.caption(
    "Train a per-organization churn model on your feature history, compare "
    "versions by holdout metrics, and promote the best one to production. "
    "Models are trained as-of to prevent leakage and are fully versioned."
)

can_train = ctx.role in (Role.ADMIN, Role.ANALYST)

# --- Train -------------------------------------------------------------------

with st.container(border=True):
    st.subheader("Train a new model")
    col1, col2, col3 = st.columns([1, 1, 1])
    horizon = col1.selectbox(
        "Prediction horizon (days)", SUPPORTED_HORIZONS, index=len(SUPPORTED_HORIZONS) - 1
    )
    seed = col2.number_input("Random seed", min_value=0, value=42, step=1)
    col3.markdown("&nbsp;")
    if can_train:
        if col3.button("Train model", type="primary"):
            try:
                with st.spinner("Assembling as-of dataset and training…"):
                    model = facade.train_churn_model(
                        ctx, TrainRequest(horizon_days=int(horizon), seed=int(seed))
                    )
                gate = "passed" if model.metrics.passed_quality_gate else "below floor"
                st.success(
                    f"Trained v{model.version} ({model.algorithm}); "
                    f"holdout ROC-AUC {model.metrics.roc_auc:.3f}, quality gate {gate}. "
                    "Promote it below to make it the production model."
                )
            except RetainXError as exc:
                st.error(str(exc))
    else:
        st.info("Training a model requires admin or analyst.")

st.divider()

# --- Registry / history ------------------------------------------------------

st.subheader("Training history")
models = facade.list_models(ctx)
if not models:
    st.info(
        "No models trained yet. Import customers, compute features over time, "
        "then train. Training needs enough labeled history (churned customers)."
    )
    st.stop()

production = next((m for m in models if m.is_production), None)
if production is not None:
    st.success(
        f"⭐ Production model: v{production.version} ({production.algorithm}) — "
        f"ROC-AUC {production.metrics.roc_auc:.3f}, feature set {production.feature_set_version}"
    )
else:
    st.warning("No production model yet. Promote a trained version below.")

st.dataframe(
    [
        {
            "": "⭐" if m.is_production else "",
            "Version": m.version,
            "Algorithm": m.algorithm,
            "Status": m.status.value,
            "Horizon": f"{m.horizon_days}d" if m.horizon_days else "—",
            "ROC-AUC": round(m.metrics.roc_auc, 3),
            "PR-AUC": round(m.metrics.pr_auc, 3),
            "Brier": round(m.metrics.brier, 3),
            "Precision": round(m.metrics.precision, 3),
            "Recall": round(m.metrics.recall, 3),
            "F1": round(m.metrics.f1, 3),
            "Calibration": m.metrics.calibration_method,
            "Gate": "✓" if m.metrics.passed_quality_gate else "✗",
            "Rows": m.training_rows,
            "Trained": m.trained_at.strftime("%Y-%m-%d %H:%M"),
        }
        for m in models
    ],
    use_container_width=True,
    hide_index=True,
)

# --- Detail + promote --------------------------------------------------------

labels = {f"v{m.version} — {m.algorithm} ({m.status.value})": m for m in models}
choice = st.selectbox("Inspect a version", list(labels), index=0)
selected = labels[choice]

with st.container(border=True):
    left, right = st.columns(2)
    with left:
        st.markdown(f"**Version {selected.version}** · `{selected.algorithm}`")
        st.write(f"Status: `{selected.status.value}`")
        st.write(f"Feature set: `{selected.feature_set_version}`")
        st.write(f"Training rows: {selected.training_rows}")
        st.write(f"Data hash: `{selected.training_data_hash[:16]}…`")
        st.caption("The data hash pins exactly which rows and labels the model saw.")
    with right:
        m = selected.metrics
        st.metric("ROC-AUC", f"{m.roc_auc:.3f}")
        st.metric("PR-AUC", f"{m.pr_auc:.3f}")
        st.metric("Brier score", f"{m.brier:.3f}")
        st.metric("Precision @ top decile", f"{m.precision_at_top_decile:.3f}")

    st.json(selected.hyperparameters, expanded=False)

    if can_train and not selected.is_production:
        if st.button(f"Promote v{selected.version} to production", type="primary"):
            try:
                facade.promote_model(ctx, selected.id)
                st.success(f"v{selected.version} is now the production model.")
                st.rerun()
            except RetainXError as exc:
                st.error(str(exc))
    elif selected.is_production:
        st.caption("This is the current production model.")
