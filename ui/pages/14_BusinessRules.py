"""Business rules: org-defined guardrails on recommendations (FR-BRE-04).
Admin-only, matching ARCHITECTURE.md section 17.3. Presentation only — rule
evaluation happens inside recommendation generation (section 16.1 step 3).
"""

from __future__ import annotations

import json

import streamlit as st
from auth_gate import get_facade, require_authenticated

from retainx.core.exceptions import PermissionDeniedError, RetainXError
from retainx.domain.enums import Role, RuleEffect
from retainx.features.business_rules.schemas import CreateRuleRequest

st.set_page_config(page_title="RetainX — Business Rules", page_icon="⚖️", layout="wide")

facade = get_facade()
ctx = require_authenticated(facade)

st.title("⚖️ Business rules")
st.caption(
    "Declarative guardrails on generated recommendations, evaluated in ascending "
    "priority order (lower runs first). Every match is recorded on the "
    "recommendation it touched."
)

if ctx.role is not Role.ADMIN:
    st.info("Managing business rules requires admin.")
    st.stop()

try:
    rules = facade.list_business_rules(ctx)
except PermissionDeniedError:
    st.info("Managing business rules requires admin.")
    st.stop()

st.subheader("Active and inactive rules")
st.dataframe(
    [
        {
            "Priority": r.priority,
            "Name": r.name,
            "Effect": r.effect.value,
            "Conditions": json.dumps(r.conditions),
            "Active": "✓" if r.is_active else "✗",
        }
        for r in rules
    ],
    use_container_width=True,
    hide_index=True,
)

for rule in rules:
    with st.container(border=True):
        st.markdown(f"**{rule.name}** · priority {rule.priority} · `{rule.effect.value}`")
        st.json(rule.conditions, expanded=False)
        cols = st.columns(3)
        if cols[0].button("Deactivate" if rule.is_active else "Activate", key=f"toggle-{rule.id}"):
            try:
                facade.toggle_business_rule(ctx, rule.id, not rule.is_active)
                st.rerun()
            except RetainXError as exc:
                st.error(str(exc))
        if cols[1].button("Delete", key=f"delete-{rule.id}"):
            try:
                facade.delete_business_rule(ctx, rule.id)
                st.rerun()
            except RetainXError as exc:
                st.error(str(exc))

st.divider()

st.subheader("Create a rule")
st.caption(
    'Conditions are a JSON list of `{"field": ..., "op": "eq"|"in", "value": ...}` '
    "clauses, ANDed together. Available fields: `action_code`, `value_tier`, `risk_band`."
)
with st.form("create_rule"):
    name = st.text_input("Name")
    priority = st.number_input("Priority (lower runs first)", min_value=0, value=100, step=1)
    effect = st.selectbox("Effect", list(RuleEffect), format_func=lambda e: e.value)
    conditions_text = st.text_area(
        "Conditions (JSON list)",
        value='[{"field": "value_tier", "op": "eq", "value": "Platinum"}]',
        height=100,
    )
    if st.form_submit_button("Create rule", type="primary"):
        try:
            conditions = json.loads(conditions_text)
            facade.create_business_rule(
                ctx,
                CreateRuleRequest(
                    name=name, priority=int(priority), conditions=conditions, effect=effect
                ),
            )
            st.success("Rule created.")
            st.rerun()
        except json.JSONDecodeError as exc:
            st.error(f"Conditions must be valid JSON: {exc}")
        except RetainXError as exc:
            st.error(str(exc))
