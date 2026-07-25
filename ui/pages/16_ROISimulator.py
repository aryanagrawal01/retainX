"""ROI simulator: what-if scenarios for a retention campaign before it's
built (FR-ROI, ARCHITECTURE.md section 3.15). Presentation only — the
three-band math and default-uplift lookup happen in ``RoiSimulatorService``.
"""

from __future__ import annotations

import streamlit as st
from auth_gate import get_facade, require_authenticated

from retainx.core.exceptions import RetainXError
from retainx.domain.enums import Role
from retainx.features.campaigns.schemas import CohortFilterDTO
from retainx.features.recommendations.defaults import DEFAULT_ACTIONS
from retainx.features.roi.schemas import ScenarioRequest

st.set_page_config(page_title="RetainX — ROI Simulator", page_icon="📊", layout="wide")

_MIN_COMPARE = 2

facade = get_facade()
ctx = require_authenticated(facade)

st.title("📊 ROI Simulator")
st.caption(
    "Explore expected cost, revenue saved, and ROI for a retention campaign "
    "before building it — three bands (pessimistic/expected/optimistic) on "
    "an uplift that defaults from historical action effectiveness."
)

can_simulate = ctx.role in (Role.ADMIN, Role.EXECUTIVE, Role.ANALYST, Role.CAMPAIGN_MANAGER)
if not can_simulate:
    st.info("The ROI simulator requires admin, executive, analyst, or campaign manager.")
    st.stop()

if "roi_last_request" not in st.session_state:
    st.session_state.roi_last_request = None
    st.session_state.roi_last_result = None

st.subheader("Run a scenario")
action_codes = [a["code"] for a in DEFAULT_ACTIONS]
with st.form("simulate_roi"):
    action_code = st.selectbox("Action", action_codes)
    cost_per_customer = st.number_input(
        "Cost per customer ($)", min_value=0.0, value=10.0, step=5.0
    )
    fixed_cost = st.number_input("Fixed cost ($)", min_value=0.0, value=0.0, step=50.0)
    use_default_uplift = st.checkbox("Use uplift from historical effectiveness", value=True)
    uplift_override = None
    if not use_default_uplift:
        uplift_override = st.slider("Expected uplift", min_value=0.0, max_value=1.0, value=0.2)
    st.caption("Cohort filter (leave blank to target every customer):")
    filter_cols = st.columns(2)
    region = filter_cols[0].text_input("Region")
    product = filter_cols[1].text_input("Product")
    if st.form_submit_button("Simulate", type="primary"):
        req = ScenarioRequest(
            action_code=action_code,
            cohort_filter=CohortFilterDTO(region=region or None, product=product or None),
            cost_per_customer=cost_per_customer,
            fixed_cost=fixed_cost,
            expected_uplift=uplift_override,
        )
        try:
            result = facade.simulate_roi(ctx, req)
            st.session_state.roi_last_request = req
            st.session_state.roi_last_result = result
        except RetainXError as exc:
            st.error(str(exc))

result = st.session_state.roi_last_result
if result is not None:
    st.divider()
    st.subheader(f"Result: {result.action_name}")
    uplift_note = "default from history" if result.uplift_is_default else "your override"
    st.caption(
        f"Cohort size: {result.cohort_size} · base uplift {result.base_uplift:.0%} ({uplift_note})"
    )

    cols = st.columns(3)
    for col, band in zip(cols, result.bands, strict=True):
        with col:
            st.markdown(f"**{band.band.title()}** (uplift {band.uplift:.0%})")
            st.metric("Expected retained", f"{band.expected_customers_retained:.1f}")
            st.metric("Revenue saved", f"${band.revenue_saved:,.2f}")
            st.metric("Campaign cost", f"${band.campaign_cost:,.2f}")
            st.metric("Net gain", f"${band.net_gain:,.2f}")
            st.metric("ROI", f"{band.roi_pct:.1%}" if band.roi_pct is not None else "—")

    if result.break_even_uplift is not None:
        st.caption(f"Break-even uplift: {result.break_even_uplift:.1%}")

    with st.form("save_scenario"):
        name = st.text_input("Scenario name", value=f"{result.action_name} scenario")
        if st.form_submit_button("Save scenario"):
            try:
                facade.save_roi_scenario(ctx, name, st.session_state.roi_last_request, result)
                st.success("Scenario saved.")
                st.rerun()
            except RetainXError as exc:
                st.error(str(exc))

st.divider()

st.subheader("Saved scenarios")
scenarios = facade.list_roi_scenarios(ctx)
if not scenarios:
    st.info("No saved scenarios yet.")
else:
    st.dataframe(
        [
            {
                "Name": s.name,
                "Action": s.result.action_name,
                "Cohort size": s.result.cohort_size,
                "Campaign cost": f"${s.result.campaign_cost:,.2f}",
                "Saved": s.created_at.strftime("%Y-%m-%d %H:%M"),
            }
            for s in scenarios
        ],
        use_container_width=True,
        hide_index=True,
    )

    options = {f"{s.name} ({s.created_at:%Y-%m-%d})": s.id for s in scenarios}
    selection = st.selectbox(
        "Convert a scenario to a draft campaign", list(options), index=None, placeholder="Select…"
    )
    if selection is not None and st.button("Convert to draft campaign"):
        try:
            campaign = facade.convert_scenario_to_campaign(ctx, options[selection])
            st.success(f"Draft campaign '{campaign.name}' created. See Campaigns to continue.")
        except RetainXError as exc:
            st.error(str(exc))

    if len(scenarios) >= _MIN_COMPARE:
        st.write("**Compare scenarios**")
        compare_selection = st.multiselect(
            "Choose scenarios to compare", list(options), default=list(options)[:_MIN_COMPARE]
        )
        if len(compare_selection) >= _MIN_COMPARE:
            comparison = facade.compare_roi_scenarios(
                ctx, [options[label] for label in compare_selection]
            )
            st.dataframe(
                [
                    {
                        "Name": s.name,
                        "Cohort size": s.result.cohort_size,
                        "Campaign cost": f"${s.result.campaign_cost:,.2f}",
                        "Expected net gain": next(
                            f"${b.net_gain:,.2f}" for b in s.result.bands if b.band == "expected"
                        ),
                        "Expected ROI": next(
                            (f"{b.roi_pct:.1%}" if b.roi_pct is not None else "—")
                            for b in s.result.bands
                            if b.band == "expected"
                        ),
                    }
                    for s in comparison.scenarios
                ],
                use_container_width=True,
                hide_index=True,
            )
