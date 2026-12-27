"""Team administration: members, roles, invitations (Admin only).

The service layer enforces RBAC; the UI check merely hides the page body
from non-admins.
"""

from __future__ import annotations

import streamlit as st
from auth_gate import get_facade, require_authenticated
from pydantic import ValidationError as SchemaValidationError

from retainx.core.exceptions import RetainXError
from retainx.core.pagination import PageRequest
from retainx.domain.enums import Role
from retainx.features.organization.schemas import InviteUserRequest

st.set_page_config(page_title="RetainX — Team", page_icon="👥", layout="wide")

facade = get_facade()
ctx = require_authenticated(facade)

st.title("👥 Team")

if ctx.role is not Role.ADMIN:
    st.info("Team administration is available to organization admins only.")
    st.stop()

# --- Invite ------------------------------------------------------------------

st.subheader("Invite a team member")
with st.form("invite"):
    email = st.text_input("Email")
    role_value = st.selectbox("Role", [role.value for role in Role], index=2)
    if st.form_submit_button("Create invitation", type="primary"):
        try:
            invitation = facade.invite_user(
                ctx, InviteUserRequest(email=email, role=Role(role_value))
            )
            st.success(
                f"Invitation created for {invitation.email} "
                f"(expires {invitation.expires_at:%Y-%m-%d %H:%M} UTC). "
                "Share this one-time token with them — it cannot be shown again:"
            )
            st.code(invitation.token or "", language=None)
        except SchemaValidationError as exc:
            st.error("; ".join(err["msg"] for err in exc.errors()))
        except RetainXError as exc:
            st.error(str(exc))

# --- Members -----------------------------------------------------------------

st.subheader("Members")
page = facade.list_users(ctx, PageRequest(page=1, page_size=100))
for user in page.items:
    col_name, col_role, col_actions = st.columns([3, 2, 2])
    status = "" if user.is_active else " · deactivated"
    col_name.write(f"**{user.full_name}**  \n{user.email}{status}")

    if user.id == ctx.user_id:
        col_role.write(f"{user.role.value} (you)")
        continue
    if not user.is_active:
        col_role.write(user.role.value)
        continue

    roles = [role.value for role in Role]
    new_role_value = col_role.selectbox(
        "Role",
        roles,
        index=roles.index(user.role.value),
        key=f"role_{user.id}",
        label_visibility="collapsed",
    )
    try:
        if new_role_value != user.role.value:
            facade.set_user_role(ctx, user.id, Role(new_role_value))
            st.rerun()
        if col_actions.button("Deactivate", key=f"deact_{user.id}"):
            facade.deactivate_user(ctx, user.id)
            st.rerun()
    except RetainXError as exc:
        st.error(str(exc))

st.caption(f"{page.total} member(s)")
