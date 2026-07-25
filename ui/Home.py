"""RetainX home: sign-in / registration when anonymous, workspace when signed in.

Presentation only — every action goes through the application facade.
"""

from __future__ import annotations

import streamlit as st
from auth_gate import clear_token, current_context, get_facade, sign_out, store_token
from pydantic import ValidationError as SchemaValidationError

from retainx.app.facade import AppFacade
from retainx.core.auth_context import AuthContext
from retainx.core.exceptions import ConfigurationError, RetainXError
from retainx.features.auth.schemas import (
    AcceptInviteRequest,
    ChangePasswordRequest,
    LoginRequest,
    RegisterOrgRequest,
)

st.set_page_config(
    page_title="RetainX",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)


def _submit(action: str, fn: object) -> None:
    """Run a facade call and surface typed errors as friendly messages."""
    try:
        fn()  # type: ignore[operator]
        st.rerun()
    except SchemaValidationError as exc:
        st.error("; ".join(err["msg"] for err in exc.errors()))
    except RetainXError as exc:
        st.error(str(exc))


def render_anonymous(facade: AppFacade) -> None:
    st.title("📈 RetainX")
    st.caption("Predict Churn. Preserve Revenue. Drive Growth.")

    sign_in, create_org, join = st.tabs(["Sign in", "Create organization", "Join with invitation"])

    with sign_in, st.form("login"):
        email = st.text_input("Email")
        password = st.text_input("Password", type="password")
        if st.form_submit_button("Sign in", type="primary"):
            _submit(
                "login",
                lambda: store_token(
                    facade.login(LoginRequest(email=email, password=password)).token
                ),
            )

    with create_org, st.form("register"):
        org_name = st.text_input("Organization name")
        full_name = st.text_input("Your full name")
        reg_email = st.text_input("Work email")
        reg_password = st.text_input("Password (min 10 characters)", type="password")
        if st.form_submit_button("Create organization", type="primary"):
            _submit(
                "register",
                lambda: store_token(
                    facade.register_organization(
                        RegisterOrgRequest(
                            organization_name=org_name,
                            email=reg_email,
                            password=reg_password,
                            full_name=full_name,
                        )
                    ).token
                ),
            )

    with join, st.form("accept_invite"):
        token = st.text_input("Invitation token")
        inv_name = st.text_input("Your full name", key="inv_full_name")
        inv_password = st.text_input(
            "Choose a password (min 10 characters)", type="password", key="inv_password"
        )
        if st.form_submit_button("Join organization", type="primary"):
            _submit(
                "accept_invitation",
                lambda: store_token(
                    facade.accept_invitation(
                        AcceptInviteRequest(token=token, full_name=inv_name, password=inv_password)
                    ).token
                ),
            )


def render_workspace(facade: AppFacade, ctx: AuthContext) -> None:
    org = facade.get_org(ctx)
    info = facade.info
    health = facade.system_health()

    with st.sidebar:
        st.markdown(f"**{org.name}**")
        st.caption(f"Role: {ctx.role.value}")
        if st.button("Sign out"):
            sign_out(facade, ctx)
            st.rerun()

    st.title(f"📈 {info.name}")
    st.caption("Predict Churn. Preserve Revenue. Drive Growth.")

    left, middle, right = st.columns(3)
    left.metric("Organization", org.name)
    middle.metric("Environment", info.environment.value)
    right.metric("System status", "Operational" if health.ok else "Degraded")

    st.subheader("System health")
    for check in health.checks:
        icon = "✅" if check.ok else "❌"
        st.write(f"{icon} **{check.name}** — {check.detail}")

    with st.expander("Change password"), st.form("change_password"):
        current = st.text_input("Current password", type="password")
        new = st.text_input("New password (min 10 characters)", type="password")
        if st.form_submit_button("Change password"):

            def _change() -> None:
                facade.change_password(
                    ctx, ChangePasswordRequest(current_password=current, new_password=new)
                )
                clear_token()  # all sessions are revoked by design

            _submit("change_password", _change)

    st.divider()
    st.caption(
        "Milestone 14 of 16 — the AI Business Copilot: grounded, cited "
        "answers over stored metrics, with an honest cannot-answer for "
        "anything else. Notifications/reports and hardening come next."
    )


def render() -> None:
    try:
        facade = get_facade()
    except ConfigurationError as exc:
        st.error(f"RetainX cannot start: {exc}")
        st.stop()
        return

    ctx = current_context(facade)
    if ctx is None:
        render_anonymous(facade)
    else:
        render_workspace(facade, ctx)


render()
