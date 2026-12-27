"""Shared dependencies: the process-wide container and request authentication."""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status

from retainx.app.container import Container
from retainx.app.facade import AppFacade
from retainx.core.auth_context import AuthContext
from retainx.core.exceptions import RetainXError


@lru_cache(maxsize=1)
def get_container() -> Container:
    """One container per process, exactly as the Streamlit entrypoint builds it."""
    return Container()


@lru_cache(maxsize=1)
def get_facade() -> AppFacade:
    return AppFacade(get_container())


def current_context(
    authorization: Annotated[str | None, Header()] = None,
) -> AuthContext:
    """Resolve the caller's session into an ``AuthContext``.

    The token is the one ``POST /api/auth/login`` returns. Every downstream
    service re-checks permissions against this context and binds the org for
    row-level security, so the adapter never has to make an access decision of
    its own.
    """
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": "NotAuthenticated", "message": "Sign in to continue."},
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = authorization.split(" ", 1)[1].strip()
    try:
        return get_facade().verify_session(token)
    except RetainXError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": type(exc).__name__, "message": str(exc)},
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


CurrentContext = Annotated[AuthContext, Depends(current_context)]
Facade = Annotated[AppFacade, Depends(get_facade)]
