"""Campaigns & closed-loop learning: draft/approve/activate targeted retention
campaigns, track member contact/outcomes, and see realized performance feed
back into action effectiveness (FR-CAM, FR-CLL, ARCHITECTURE.md section 9.5).
Presentation only — cohort resolution, baseline-freezing, and the closed-loop
Bayesian update all happen in ``CampaignService``.
"""

from __future__ import annotations

import streamlit as st
from auth_gate import get_facade, require_authenticated

from retainx.core.exceptions import RetainXError
from retainx.core.pagination import PageRequest
from retainx.domain.enums import CampaignOutcome, CampaignStatus, Role
from retainx.features.campaigns.schemas import CohortFilterDTO, CreateCampaignRequest
from retainx.features.recommendations.defaults import DEFAULT_ACTIONS

st.set_page_config(page_title="RetainX — Campaigns", page_icon="📣", layout="wide")

facade = get_facade()
ctx = require_authenticated(facade)

st.title("📣 Campaigns")
st.caption(
    "Draft, approve, and activate targeted retention campaigns. Activating "
    "enrolls the matching cohort and freezes each member's churn probability "
    "and MRR as a baseline; recorded outcomes feed back into action "
    "effectiveness for future recommendations."
)

can_manage = ctx.role in (Role.ADMIN, Role.CAMPAIGN_MANAGER)
can_approve = ctx.role in (Role.ADMIN, Role.EXECUTIVE)

campaigns = facade.list_campaigns(ctx, PageRequest(page=1, page_size=200))

st.subheader("All campaigns")
if campaigns.total == 0:
    st.info("No campaigns yet.")
else:
    st.dataframe(
        [
            {
                "Name": c.name,
                "Status": c.status.value,
                "Action": c.action_name,
                "Budget": f"${c.budget:,.2f}",
                "Members": c.member_count,
            }
            for c in campaigns.items
        ],
        use_container_width=True,
        hide_index=True,
    )

    options = {f"{c.name} ({c.status.value})": c.id for c in campaigns.items}
    selection = st.selectbox("Inspect a campaign", list(options), index=None, placeholder="Select…")

    if selection is not None:
        campaign_id = options[selection]
        campaign = facade.get_campaign(ctx, campaign_id)

        with st.container(border=True):
            st.markdown(f"### {campaign.name}")
            st.caption(campaign.objective or "No objective set.")
            cols = st.columns(4)
            cols[0].metric("Status", campaign.status.value)
            cols[1].metric("Action", campaign.action_name)
            cols[2].metric("Budget", f"${campaign.budget:,.2f}")
            cols[3].metric("Members", campaign.member_count)

            is_terminal = campaign.status in (
                CampaignStatus.CANCELLED,
                CampaignStatus.COMPLETED,
                CampaignStatus.ARCHIVED,
            )
            if can_manage or can_approve:
                st.write("**Lifecycle actions**")
                action_cols = st.columns(5)
                try:
                    if (
                        can_manage
                        and campaign.status is CampaignStatus.DRAFT
                        and action_cols[0].button("Submit for approval", key="submit")
                    ):
                        facade.submit_campaign_for_approval(ctx, campaign_id)
                        st.rerun()
                    if campaign.status is CampaignStatus.PENDING_APPROVAL and can_approve:
                        if action_cols[1].button("Approve", key="approve"):
                            facade.approve_campaign(ctx, campaign_id)
                            st.rerun()
                        if action_cols[2].button("Reject", key="reject"):
                            facade.reject_campaign(ctx, campaign_id)
                            st.rerun()
                    if (
                        can_manage
                        and campaign.status is CampaignStatus.APPROVED
                        and action_cols[3].button("Activate", key="activate")
                    ):
                        facade.activate_campaign(ctx, campaign_id)
                        st.rerun()
                    if (
                        can_manage
                        and not is_terminal
                        and action_cols[4].button("Cancel", key="cancel")
                    ):
                        facade.cancel_campaign(ctx, campaign_id)
                        st.rerun()
                except RetainXError as exc:
                    st.error(str(exc))

            if campaign.status in (CampaignStatus.ACTIVE, CampaignStatus.COMPLETED):
                st.divider()
                st.write("**Performance**")
                perf = facade.get_campaign_performance(ctx, campaign_id)
                perf_cols = st.columns(4)
                perf_cols[0].metric("Contacted", perf.contacted_count)
                perf_cols[1].metric("Retained", perf.retained_count)
                perf_cols[2].metric("Churned", perf.churned_count)
                perf_cols[3].metric(
                    "Retention lift",
                    f"{perf.retention_lift:+.1%}" if perf.retention_lift is not None else "—",
                )
                perf_cols2 = st.columns(3)
                perf_cols2[0].metric("Revenue saved", f"${perf.realized_revenue_saved:,.2f}")
                perf_cols2[1].metric("Realized cost", f"${perf.realized_cost:,.2f}")
                perf_cols2[2].metric(
                    "ROI", f"{perf.realized_roi:.1%}" if perf.realized_roi is not None else "—"
                )

                st.write("**Members**")
                members = facade.list_campaign_members(ctx, campaign_id)
                st.dataframe(
                    [
                        {
                            "Customer": m.name,
                            "Baseline churn prob.": f"{m.baseline_churn_prob:.0%}",
                            "Baseline MRR": f"${m.baseline_mrr:,.2f}",
                            "Contacted": "✓" if m.contacted_at else "—",
                            "Outcome": m.outcome.value,
                        }
                        for m in members
                    ],
                    use_container_width=True,
                    hide_index=True,
                )

                if can_manage:
                    pending = [m for m in members if m.outcome is CampaignOutcome.PENDING]
                    if pending:
                        member_options = {
                            f"{m.name} ({m.external_customer_id})": m.id for m in pending
                        }
                        member_selection = st.selectbox(
                            "Record contact / outcome for", list(member_options)
                        )
                        member_id = member_options[member_selection]
                        record_cols = st.columns(4)
                        if record_cols[0].button("Mark contacted", key="contact"):
                            try:
                                facade.record_campaign_contact(ctx, member_id)
                                st.rerun()
                            except RetainXError as exc:
                                st.error(str(exc))
                        outcome_choices = (
                            CampaignOutcome.RETAINED,
                            CampaignOutcome.CHURNED,
                            CampaignOutcome.EXCLUDED,
                        )
                        for i, outcome in enumerate(outcome_choices, start=1):
                            label = outcome.value.title()
                            if record_cols[i].button(label, key=f"outcome-{outcome}"):
                                try:
                                    facade.record_campaign_outcome(ctx, member_id, outcome)
                                    st.rerun()
                                except RetainXError as exc:
                                    st.error(str(exc))
                    else:
                        st.caption("No pending members left to record outcomes for.")

st.divider()

st.subheader("Create a campaign")
if not can_manage:
    st.info("Creating campaigns requires admin or campaign manager.")
else:
    action_codes = [a["code"] for a in DEFAULT_ACTIONS]
    with st.form("create_campaign"):
        name = st.text_input("Name")
        objective = st.text_input("Objective (optional)")
        action_code = st.selectbox(
            "Action",
            action_codes,
            help="Run recommendations at least once first so the action catalog is seeded.",
        )
        budget = st.number_input("Budget ($)", min_value=0.0, value=1000.0, step=100.0)
        cost_per_customer = st.number_input(
            "Cost per customer ($)", min_value=0.0, value=10.0, step=5.0
        )
        st.caption("Cohort filter (leave blank to target every customer):")
        filter_cols = st.columns(2)
        region = filter_cols[0].text_input("Region")
        product = filter_cols[1].text_input("Product")
        if st.form_submit_button("Create campaign", type="primary"):
            try:
                facade.create_campaign(
                    ctx,
                    CreateCampaignRequest(
                        name=name,
                        objective=objective or None,
                        action_code=action_code,
                        budget=budget,
                        cost_per_customer=cost_per_customer,
                        cohort_filter=CohortFilterDTO(
                            region=region or None, product=product or None
                        ),
                    ),
                )
                st.success("Campaign created as a draft.")
                st.rerun()
            except RetainXError as exc:
                st.error(str(exc))
