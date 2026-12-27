"""Session verification and role gating for Streamlit pages.

The token lives in ``st.session_state``; every rerun re-verifies it against
the server-side session (revocation, idle/absolute expiry). UI gating here is
cosmetic convenience — enforcement lives in the service layer (section 17.2).
"""

from __future__ import annotations

import streamlit as st

from retainx.app.container import Container
from retainx.app.facade import AppFacade
from retainx.core.auth_context import AuthContext
from retainx.core.exceptions import RetainXError

_TOKEN_KEY = "auth_token"


@st.cache_resource(show_spinner="Starting RetainX...")
def get_facade() -> AppFacade:
    return AppFacade(Container())


def store_token(token: str) -> None:
    st.session_state[_TOKEN_KEY] = token


def clear_token() -> None:
    st.session_state.pop(_TOKEN_KEY, None)


def current_context(facade: AppFacade) -> AuthContext | None:
    """The verified caller, or None when signed out / session expired."""
    token = st.session_state.get(_TOKEN_KEY)
    if not token:
        return None
    try:
        return facade.verify_session(token)
    except RetainXError:
        clear_token()
        return None


def require_authenticated(facade: AppFacade) -> AuthContext:
    """Gate for pages: render a sign-in prompt and halt when anonymous."""
    ctx = current_context(facade)
    if ctx is None:
        st.warning("Please sign in from the Home page to continue.")
        st.stop()
        raise RuntimeError("unreachable")  # st.stop() never returns
    return ctx


def sign_out(facade: AppFacade, ctx: AuthContext) -> None:
    facade.logout(ctx)
    clear_token()
