"""RetainX landing shell.

Presentation only: renders instance info and live system health from the
application facade. No business logic lives in this layer.
"""

from __future__ import annotations

import streamlit as st

from retainx.app.container import Container
from retainx.app.facade import AppFacade
from retainx.core.exceptions import ConfigurationError

st.set_page_config(
    page_title="RetainX",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)


@st.cache_resource(show_spinner="Starting RetainX...")
def get_facade() -> AppFacade:
    return AppFacade(Container())


def render() -> None:
    try:
        facade = get_facade()
    except ConfigurationError as exc:
        st.error(f"RetainX cannot start: {exc}")
        st.stop()
        return

    info = facade.info
    health = facade.system_health()

    st.title(f"📈 {info.name}")
    st.caption("Predict Churn. Preserve Revenue. Drive Growth.")

    left, middle, right = st.columns(3)
    left.metric("Version", info.version)
    middle.metric("Environment", info.environment.value)
    right.metric("System status", "Operational" if health.ok else "Degraded")

    st.subheader("System health")
    for check in health.checks:
        icon = "✅" if check.ok else "❌"
        st.write(f"{icon} **{check.name}** — {check.detail}")

    if not health.ok:
        st.warning(
            "One or more readiness checks failed. "
            "See container logs or run `python -m retainx.observability.healthcheck`."
        )

    st.divider()
    st.caption(
        "Milestone 1 of 15 — platform skeleton. "
        "Identity, tenancy, and RBAC arrive in Milestone 2."
    )


render()
