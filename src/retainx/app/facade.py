"""Application facade: the single entry point the UI is allowed to import.

Streamlit pages call typed facade methods and receive DTOs/dataclasses —
never ORM entities, sessions, or repositories (ARCHITECTURE.md section 11.1).
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

import retainx
from retainx.app.container import Container
from retainx.core.auth_context import AuthContext
from retainx.core.pagination import Page, PageRequest
from retainx.domain.enums import Environment, Role
from retainx.features.audit.schemas import AuditLogDTO
from retainx.features.auth.schemas import (
    AcceptInviteRequest,
    AuthResult,
    ChangePasswordRequest,
    LoginRequest,
    RegisterOrgRequest,
    UserDTO,
)
from retainx.features.organization.schemas import (
    InvitationDTO,
    InviteUserRequest,
    OrganizationDTO,
    UpdateOrgRequest,
)
from retainx.observability.health import ReadinessReport, readiness


@dataclass(frozen=True, slots=True)
class AppInfo:
    """Static facts about this running instance, for the UI shell."""

    name: str
    version: str
    environment: Environment


class AppFacade:
    """Facade over the service layer. Grows one surface per milestone."""

    def __init__(self, container: Container) -> None:
        self._container = container

    @property
    def info(self) -> AppInfo:
        settings = self._container.settings
        return AppInfo(
            name=settings.app_name,
            version=retainx.__version__,
            environment=settings.environment,
        )

    def system_health(self) -> ReadinessReport:
        """Live readiness of this instance (database, migrations)."""
        return readiness(self._container.engine, self._container.settings.alembic_ini)

    # --- Authentication ------------------------------------------------------

    def register_organization(self, req: RegisterOrgRequest) -> AuthResult:
        return self._container.auth_service.register_organization(req)

    def login(self, req: LoginRequest) -> AuthResult:
        return self._container.auth_service.login(req)

    def logout(self, ctx: AuthContext) -> None:
        self._container.auth_service.logout(ctx)

    def verify_session(self, token: str) -> AuthContext:
        return self._container.auth_service.verify_session(token)

    def change_password(self, ctx: AuthContext, req: ChangePasswordRequest) -> None:
        self._container.auth_service.change_password(ctx, req)

    def accept_invitation(self, req: AcceptInviteRequest) -> AuthResult:
        return self._container.auth_service.accept_invitation(req)

    # --- Organization management --------------------------------------------

    def get_org(self, ctx: AuthContext) -> OrganizationDTO:
        return self._container.organization_service.get_org(ctx)

    def update_org(self, ctx: AuthContext, req: UpdateOrgRequest) -> OrganizationDTO:
        return self._container.organization_service.update_org(ctx, req)

    def list_users(self, ctx: AuthContext, page: PageRequest) -> Page[UserDTO]:
        return self._container.organization_service.list_users(ctx, page)

    def invite_user(self, ctx: AuthContext, req: InviteUserRequest) -> InvitationDTO:
        return self._container.organization_service.invite_user(ctx, req)

    def set_user_role(self, ctx: AuthContext, user_id: UUID, role: Role) -> UserDTO:
        return self._container.organization_service.set_user_role(ctx, user_id, role)

    def deactivate_user(self, ctx: AuthContext, user_id: UUID) -> None:
        self._container.organization_service.deactivate_user(ctx, user_id)

    # --- Audit ---------------------------------------------------------------

    def list_audit_logs(
        self, ctx: AuthContext, page: PageRequest, action: str | None = None
    ) -> Page[AuditLogDTO]:
        return self._container.audit_service.list_page(ctx, page, action)
