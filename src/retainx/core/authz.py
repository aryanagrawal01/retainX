"""Central RBAC guard — the single authorization mechanism (section 17.2).

The permission matrix mirrors ARCHITECTURE.md section 17.3 exactly.
Deny-by-default: a permission missing from the matrix is denied for every
role. UI role-gating is cosmetic; this module is the enforcement point.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from enum import StrEnum
from typing import Final

from retainx.core.auth_context import AuthContext
from retainx.core.exceptions import PermissionDeniedError
from retainx.domain.enums import Role

_ALL_ROLES: Final[frozenset[Role]] = frozenset(Role)


class Permission(StrEnum):
    """Named capabilities; grows as milestones add guarded surfaces."""

    ORG_VIEW = "org.view"
    ORG_MANAGE = "org.manage"  # org profile, users, roles, invitations
    AUDIT_VIEW = "audit.view"
    CUSTOMER_VIEW = "customer.view"  # customer list, detail (all roles)
    DATA_IMPORT = "data.import"  # upload / validate / execute imports
    FEATURE_VIEW = "feature.view"  # view computed features (all roles)
    FEATURE_COMPUTE = "feature.compute"  # run feature engineering
    HEALTH_VIEW = "health.view"  # view health scores / distribution (all roles)
    HEALTH_COMPUTE = "health.compute"  # run health scoring
    SEGMENT_VIEW = "segment.view"  # view segments / stats (all roles)
    SEGMENT_COMPUTE = "segment.compute"  # run segmentation
    MODEL_VIEW = "model.view"  # view the model registry / metrics (all roles)
    MODEL_TRAIN = "model.train"  # train a churn model
    MODEL_PROMOTE = "model.promote"  # promote a model to production
    PREDICTION_VIEW = "prediction.view"  # view churn predictions / dashboard (all roles)
    PREDICTION_RUN = "prediction.run"  # run churn scoring
    CLV_VIEW = "clv.view"  # view CLV predictions / rankings (all roles)
    CLV_RUN = "clv.run"  # train/promote CLV models, run CLV prediction
    REVENUE_RISK_VIEW = "revenue_risk.view"  # view revenue-at-risk dashboard (all roles)
    REVENUE_RISK_RUN = "revenue_risk.run"  # compute a revenue-at-risk snapshot
    RECOMMENDATION_VIEW = "recommendation.view"  # view recommendations (all roles)
    RECOMMENDATION_RUN = "recommendation.run"  # generate/accept/dismiss recommendations
    RULE_MANAGE = "rule.manage"  # view/create/edit/toggle/delete business rules
    CAMPAIGN_VIEW = "campaign.view"  # view campaigns / performance (all roles)
    CAMPAIGN_MANAGE = "campaign.manage"  # create/edit/activate campaigns, record outcomes
    CAMPAIGN_APPROVE = "campaign.approve"  # approve/reject a submitted campaign
    ROI_SIMULATE = "roi.simulate"  # run/save/compare scenarios, convert to campaign
    COPILOT_ASK = "copilot.ask"  # ask the AI business copilot a question (all roles)
    NOTIFICATION_VIEW = "notification.view"  # view/mark-read your own notifications (all roles)
    REPORT_VIEW = "report.view"  # view/download reports (all roles)
    REPORT_GENERATE = "report.generate"  # generate a new report
    SYSTEM_HEALTH_VIEW = "system_health.view"  # admin System Health / metrics panel
    SETTINGS_VIEW = "settings.view"  # view org settings (all roles)
    SETTINGS_MANAGE = "settings.manage"  # edit org settings


PERMISSION_MATRIX: Final[Mapping[Permission, frozenset[Role]]] = {
    Permission.ORG_VIEW: _ALL_ROLES,
    Permission.ORG_MANAGE: frozenset({Role.ADMIN}),
    Permission.AUDIT_VIEW: frozenset({Role.ADMIN}),
    # Section 17.3: dashboards / customer 360 visible to every role.
    Permission.CUSTOMER_VIEW: _ALL_ROLES,
    # Section 17.3: "Import data" -> Admin, Analyst.
    Permission.DATA_IMPORT: frozenset({Role.ADMIN, Role.ANALYST}),
    Permission.FEATURE_VIEW: _ALL_ROLES,
    # Section 17.3: "Run scoring / health / segmentation" -> Admin, Analyst.
    Permission.FEATURE_COMPUTE: frozenset({Role.ADMIN, Role.ANALYST}),
    Permission.HEALTH_VIEW: _ALL_ROLES,
    Permission.HEALTH_COMPUTE: frozenset({Role.ADMIN, Role.ANALYST}),
    Permission.SEGMENT_VIEW: _ALL_ROLES,
    Permission.SEGMENT_COMPUTE: frozenset({Role.ADMIN, Role.ANALYST}),
    # Section 17.3: model registry visible to all; training/promotion is the
    # Analyst's job (UC-05), also open to Admin.
    Permission.MODEL_VIEW: _ALL_ROLES,
    Permission.MODEL_TRAIN: frozenset({Role.ADMIN, Role.ANALYST}),
    Permission.MODEL_PROMOTE: frozenset({Role.ADMIN, Role.ANALYST}),
    # Section 17.3: prediction dashboards visible to all; running scoring is
    # Admin/Analyst (same as other compute actions).
    Permission.PREDICTION_VIEW: _ALL_ROLES,
    Permission.PREDICTION_RUN: frozenset({Role.ADMIN, Role.ANALYST}),
    # Section 17.3: same shape as churn prediction — dashboards visible to
    # all, running the compute action is Admin/Analyst.
    Permission.CLV_VIEW: _ALL_ROLES,
    Permission.CLV_RUN: frozenset({Role.ADMIN, Role.ANALYST}),
    Permission.REVENUE_RISK_VIEW: _ALL_ROLES,
    Permission.REVENUE_RISK_RUN: frozenset({Role.ADMIN, Role.ANALYST}),
    # Section 17.3: "Generate recommendations" -> Admin, Analyst, Campaign
    # Manager (broader than the other compute actions — this is the CSM's
    # daily job, UC-07); dashboards visible to all.
    Permission.RECOMMENDATION_VIEW: _ALL_ROLES,
    Permission.RECOMMENDATION_RUN: frozenset({Role.ADMIN, Role.ANALYST, Role.CAMPAIGN_MANAGER}),
    # Section 17.3: "Manage org, users, settings, rules" -> Admin only, both
    # to view and to edit — rules are not surfaced to any other role.
    Permission.RULE_MANAGE: frozenset({Role.ADMIN}),
    # Section 17.3: "Create/edit campaigns, record outcomes" -> Admin, Campaign
    # Manager. "Approve campaigns" -> Admin, Executive (a different pair —
    # the approver is deliberately not the same role that builds the
    # campaign, UC-09). Dashboards visible to all.
    Permission.CAMPAIGN_VIEW: _ALL_ROLES,
    Permission.CAMPAIGN_MANAGE: frozenset({Role.ADMIN, Role.CAMPAIGN_MANAGER}),
    Permission.CAMPAIGN_APPROVE: frozenset({Role.ADMIN, Role.EXECUTIVE}),
    # Section 17.3: "ROI simulator" -> Admin, Executive, Analyst, Campaign
    # Manager (everyone except Read-only) — one row, no sub-action split.
    Permission.ROI_SIMULATE: frozenset(
        {Role.ADMIN, Role.EXECUTIVE, Role.ANALYST, Role.CAMPAIGN_MANAGER}
    ),
    # Section 17.3: "Copilot" -> every role, including Read-only (UC-13).
    Permission.COPILOT_ASK: _ALL_ROLES,
    # Notifications are each user's own inbox; visible to everyone, same as
    # the "view dashboards" row.
    Permission.NOTIFICATION_VIEW: _ALL_ROLES,
    # Section 17.3: "View dashboards / customer 360 / reports" -> all roles;
    # "Generate reports" -> Admin, Executive, Analyst, Campaign Mgr (not
    # Read-only).
    Permission.REPORT_VIEW: _ALL_ROLES,
    Permission.REPORT_GENERATE: frozenset(
        {Role.ADMIN, Role.EXECUTIVE, Role.ANALYST, Role.CAMPAIGN_MANAGER}
    ),
    # Operational/ops data, same tier as audit logs -> Admin only.
    Permission.SYSTEM_HEALTH_VIEW: frozenset({Role.ADMIN}),
    Permission.SETTINGS_VIEW: _ALL_ROLES,
    # Section 17.3: "Manage org, users, settings, rules" -> Admin.
    Permission.SETTINGS_MANAGE: frozenset({Role.ADMIN}),
}


def is_allowed(role: Role, permission: Permission) -> bool:
    return role in PERMISSION_MATRIX.get(permission, frozenset())


class AccessGuard:
    """Checks permissions and audit-logs denials (FR-RBAC-03).

    The denial recorder writes in its own transaction, because the denied
    use case's transaction is rolled back by the raised exception.
    """

    def __init__(self, denial_recorder: Callable[[AuthContext, str], None]) -> None:
        self._record_denial = denial_recorder

    def require(self, ctx: AuthContext, permission: Permission) -> None:
        if is_allowed(ctx.role, permission):
            return
        self._record_denial(ctx, permission.value)
        raise PermissionDeniedError(action=permission.value, role=ctx.role.value)
