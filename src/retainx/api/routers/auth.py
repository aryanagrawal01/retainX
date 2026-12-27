"""Authentication: sign in, sign out, and who-am-I.

The token returned here is the session token the rest of the API expects as
``Authorization: Bearer <token>``. Role comes from the session, so the client
never decides its own permissions.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, EmailStr

from retainx.api.deps import CurrentContext, Facade
from retainx.api.serialization import camelize
from retainx.features.auth.passwords import MIN_PASSWORD_LENGTH
from retainx.features.auth.schemas import (
    AcceptInviteRequest,
    LoginRequest,
    RegisterOrgRequest,
)

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginBody(BaseModel):
    email: EmailStr
    password: str


class RegisterBody(BaseModel):
    organizationName: str
    fullName: str
    email: EmailStr
    password: str


class AcceptInviteBody(BaseModel):
    token: str
    fullName: str
    password: str


def _session(result: Any) -> dict[str, Any]:
    return {
        "token": result.token,
        "user": camelize(result.user),
        "organization": camelize(result.organization),
    }


@router.get("/password-policy")
def password_policy() -> dict[str, int]:
    """So the sign-up form can state the rule instead of failing on submit."""
    return {"minLength": MIN_PASSWORD_LENGTH}


@router.post("/login")
def login(body: LoginBody, facade: Facade) -> dict[str, Any]:
    return _session(facade.login(LoginRequest(email=body.email, password=body.password)))


@router.post("/register")
def register(body: RegisterBody, facade: Facade) -> dict[str, Any]:
    """Create a new organisation and its first Admin, then sign them in.

    This is the self-serve path: the caller becomes the Admin of a brand-new,
    empty workspace. Joining an *existing* organisation is invite-only — see
    ``/auth/accept-invite`` — because an org's data must never be reachable by
    anyone who merely knows its name.
    """
    return _session(
        facade.register_organization(
            RegisterOrgRequest(
                organization_name=body.organizationName,
                email=body.email,
                password=body.password,
                full_name=body.fullName,
            )
        )
    )


@router.post("/accept-invite")
def accept_invite(body: AcceptInviteBody, facade: Facade) -> dict[str, Any]:
    """Redeem an invitation token into a user account, then sign them in.

    The inviting Admin chose the role; it is not something the invitee picks.
    """
    return _session(
        facade.accept_invitation(
            AcceptInviteRequest(
                token=body.token,
                full_name=body.fullName,
                password=body.password,
            )
        )
    )


@router.post("/logout")
def logout(ctx: CurrentContext, facade: Facade) -> dict[str, bool]:
    facade.logout(ctx)
    return {"ok": True}


@router.get("/me")
def me(ctx: CurrentContext, facade: Facade) -> dict[str, Any]:
    """Rehydrate the session on a page refresh.

    Deliberately avoids the user directory, which only Admins may read — this
    has to work for every role.
    """
    return {
        "userId": str(ctx.user_id),
        "orgId": str(ctx.org_id),
        "role": ctx.role.value,
        "organization": camelize(facade.get_org(ctx)),
    }
