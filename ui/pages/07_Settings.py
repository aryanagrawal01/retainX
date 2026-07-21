"""Organization settings: health pillar weights and band thresholds (FR-SET-01).

Admins edit; everyone can view. Changes take effect on the next health run.
"""

from __future__ import annotations

import streamlit as st
from auth_gate import get_facade, require_authenticated
from pydantic import ValidationError as SchemaValidationError

from retainx.core.exceptions import RetainXError
from retainx.domain.enums import Role
from retainx.features.settings.schemas import UpdateHealthSettingsRequest

st.set_page_config(page_title="RetainX — Settings", page_icon="⚙️", layout="wide")

facade = get_facade()
ctx = require_authenticated(facade)

st.title("⚙️ Settings")

settings = facade.get_org_settings(ctx)
is_admin = ctx.role is Role.ADMIN
if not is_admin:
    st.info("Settings are read-only for your role; admins can edit them.")

st.subheader("Health pillar weights")
st.caption("Relative importance of each pillar in the composite score.")
with st.form("weights"):
    new_weights: dict[str, float] = {}
    for pillar, weight in sorted(settings.health_weights.items()):
        new_weights[pillar] = st.number_input(
            pillar.replace("_", " ").title(),
            min_value=0.0,
            max_value=10.0,
            value=float(weight),
            step=0.25,
            disabled=not is_admin,
            key=f"w_{pillar}",
        )
    if is_admin and st.form_submit_button("Save weights", type="primary"):
        try:
            facade.update_health_settings(
                ctx, UpdateHealthSettingsRequest(health_weights=new_weights)
            )
            st.success("Weights saved. Run health scoring to apply them.")
        except (SchemaValidationError, RetainXError) as exc:
            st.error(str(exc))

st.divider()

st.subheader("Health band thresholds")
st.caption("Lower bound of each band on the 0–100 scale (healthy > warning > high risk).")
with st.form("thresholds"):
    t = settings.health_thresholds
    healthy = st.number_input(
        "Healthy ≥", 0.0, 100.0, float(t.get("healthy", 75.0)), step=1.0, disabled=not is_admin
    )
    warning = st.number_input(
        "Warning ≥", 0.0, 100.0, float(t.get("warning", 50.0)), step=1.0, disabled=not is_admin
    )
    high_risk = st.number_input(
        "High risk ≥", 0.0, 100.0, float(t.get("high_risk", 25.0)), step=1.0, disabled=not is_admin
    )
    st.caption("Anything below the high-risk threshold is Critical.")
    if is_admin and st.form_submit_button("Save thresholds", type="primary"):
        try:
            facade.update_health_settings(
                ctx,
                UpdateHealthSettingsRequest(
                    health_thresholds={
                        "healthy": healthy,
                        "warning": warning,
                        "high_risk": high_risk,
                    }
                ),
            )
            st.success("Thresholds saved. Run health scoring to apply them.")
        except (SchemaValidationError, RetainXError) as exc:
            st.error(str(exc))
