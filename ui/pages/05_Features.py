"""Feature engineering: run computation, inspect the registry, view a customer's
features (FR-FE). Presentation only; all work goes through the facade.
"""

from __future__ import annotations

import streamlit as st
from auth_gate import get_facade, require_authenticated

from retainx.core.exceptions import RetainXError
from retainx.core.pagination import PageRequest
from retainx.domain.enums import Role
from retainx.domain.read_models import CustomerFilter

st.set_page_config(page_title="RetainX — Features", page_icon="🧮", layout="wide")

facade = get_facade()
ctx = require_authenticated(facade)

st.title("🧮 Feature engineering")
st.caption(
    "Computes the `fs_v1` feature set for every customer from raw events. "
    "Features are versioned, timestamped, and computed as-of the run time so "
    "they are reproducible and free of look-ahead leakage."
)

# --- Run computation ---------------------------------------------------------

last_run = facade.latest_feature_run_at(ctx)
left, right = st.columns([2, 1])
left.metric("Last run", f"{last_run:%Y-%m-%d %H:%M} UTC" if last_run else "Never")

can_compute = ctx.role in (Role.ADMIN, Role.ANALYST)
if can_compute:
    if right.button("Compute features now", type="primary"):
        try:
            result = facade.compute_features(ctx)
            st.success(
                f"Computed {result.feature_set_version} for "
                f"{result.customers_processed} customer(s) "
                f"as of {result.computed_at:%Y-%m-%d %H:%M} UTC."
            )
        except RetainXError as exc:
            st.error(str(exc))
else:
    right.info("Running features requires admin or analyst.")

st.divider()

# --- Historical backfill -----------------------------------------------------
# Separate action, separate button. "Compute features now" above is unchanged
# and still writes a single current-day snapshot; churn training needs snapshots
# whose label window has already elapsed, which only this produces.

st.subheader("Historical backfill (for churn training)")
st.caption(
    "Churn training needs feature snapshots from far enough in the past that "
    "their label window has already closed — a snapshot computed today cannot "
    "be labelled for another 90 days, so the trainer discards it. This walks a "
    "fixed calendar grid of past cutoffs and computes each customer's features "
    "as they stood on those dates, using only the data that existed then. "
    "Safe to re-run: existing snapshots are skipped, never rewritten."
)

if can_compute:
    col_h, col_s, col_l = st.columns(3)
    horizon = col_h.number_input("Churn horizon (days)", 30, 90, 90, step=30)
    stride = col_s.number_input("Snapshot stride (days)", 7, 60, 30, step=1)
    lookback = col_l.number_input("Lookback (days)", 90, 1460, 730, step=30)

    if stride >= horizon:
        st.warning(
            f"Stride ({stride}d) must be smaller than the horizon ({horizon}d), "
            "or churn dates fall between consecutive label windows and are never observed."
        )
    elif st.button("Run historical backfill", type="secondary"):
        with st.spinner("Computing historical snapshots…"):
            try:
                result = facade.backfill_training_snapshots(
                    ctx,
                    horizon_days=int(horizon),
                    stride_days=int(stride),
                    lookback_days=int(lookback),
                )
            except RetainXError as exc:
                st.error(str(exc))
            else:
                st.success(
                    f"Wrote {result.snapshots_written} snapshot(s) across "
                    f"{result.cutoff_count} cutoff(s); skipped "
                    f"{result.snapshots_skipped} that already existed."
                )
                st.dataframe(
                    [
                        {
                            "Cutoff": f"{c.cutoff:%Y-%m-%d}",
                            "Written": c.snapshots_written,
                            "Skipped": c.snapshots_skipped,
                        }
                        for c in result.cutoffs
                    ],
                    use_container_width=True,
                    hide_index=True,
                )
                st.info("Next: train a churn model on Models → Train.")
else:
    st.info("Running a historical backfill requires admin or analyst.")

st.divider()

# --- Registry ----------------------------------------------------------------

st.subheader("Feature set: fs_v1")
definitions = facade.list_feature_definitions(ctx)
st.dataframe(
    [
        {
            "Feature": d.name,
            "Type": d.dtype,
            "Sources": ", ".join(d.sources),
            "Description": d.description,
        }
        for d in definitions
    ],
    use_container_width=True,
    hide_index=True,
)
st.caption(f"{len(definitions)} features")

st.divider()

# --- Per-customer features ---------------------------------------------------

st.subheader("Customer features")
customers = facade.list_customers(ctx, CustomerFilter(), PageRequest(page=1, page_size=100))
if customers.total == 0:
    st.info("No customers yet. Import customer data first.")
    st.stop()

options = {f"{c.name} ({c.external_customer_id})": c.id for c in customers.items}
selection = st.selectbox("Choose a customer", list(options), index=None, placeholder="Select…")
if selection is not None:
    try:
        result = facade.get_customer_features(ctx, options[selection])
    except RetainXError:
        st.warning("No features computed for this customer yet. Run feature computation above.")
    else:
        st.caption(
            f"{result.feature_set_version} · computed {result.computed_at:%Y-%m-%d %H:%M} UTC"
        )
        st.dataframe(
            [{"Feature": name, "Value": value} for name, value in result.features.items()],
            use_container_width=True,
            hide_index=True,
        )
