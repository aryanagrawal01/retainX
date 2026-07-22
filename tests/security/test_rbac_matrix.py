"""RBAC security suite: every guarded service method x every role.

Expected outcomes come from the permission matrix (ARCHITECTURE.md section
17.3). This suite is a merge blocker and grows with every milestone that adds
guarded surfaces.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest

from retainx.core.authz import PERMISSION_MATRIX, Permission
from retainx.core.exceptions import PermissionDeniedError
from retainx.core.pagination import PageRequest
from retainx.domain.enums import ImportEntityType, Role
from retainx.domain.read_models import CustomerFilter
from retainx.features.organization.schemas import InviteUserRequest, UpdateOrgRequest
from tests.factories import unique_email
from tests.harness import Harness

_CUSTOMER_CSV = b"external_customer_id,name,mrr,status\nC1,Acme,100,active\n"
_CUSTOMER_MAPPING = {
    "external_customer_id": "external_customer_id",
    "name": "name",
    "mrr": "mrr",
    "status": "status",
}

# Every guarded method: (label, permission, invoker). The invoker sets up any
# data the ALLOWED path needs, so a pass truly exercises the method body.
GuardedCall = tuple[str, Permission, Callable[[Harness, object], object]]


def _get_org(h: Harness, ctx: object) -> object:
    return h.org_service.get_org(ctx)  # type: ignore[arg-type]


def _update_org(h: Harness, ctx: object) -> object:
    return h.org_service.update_org(ctx, UpdateOrgRequest(name="Renamed Co"))  # type: ignore[arg-type]


def _list_users(h: Harness, ctx: object) -> object:
    return h.org_service.list_users(ctx, PageRequest())  # type: ignore[arg-type]


def _invite_user(h: Harness, ctx: object) -> object:
    return h.org_service.invite_user(  # type: ignore[arg-type]
        ctx, InviteUserRequest(email=unique_email(), role=Role.ANALYST)
    )


def _set_user_role(h: Harness, ctx: object) -> object:
    target = h.seed_member(h.last_org, role=Role.ANALYST)
    return h.org_service.set_user_role(ctx, target.id, Role.EXECUTIVE)  # type: ignore[arg-type]


def _deactivate_user(h: Harness, ctx: object) -> object:
    target = h.seed_member(h.last_org, role=Role.ANALYST)
    return h.org_service.deactivate_user(ctx, target.id)  # type: ignore[arg-type]


def _list_audit(h: Harness, ctx: object) -> object:
    return h.audit_service.list_page(ctx, PageRequest())  # type: ignore[arg-type]


def _import_preview(h: Harness, ctx: object) -> object:
    return h.import_service.preview(  # type: ignore[arg-type]
        ctx, ImportEntityType.CUSTOMERS, "c.csv", _CUSTOMER_CSV
    )


def _import_create(h: Harness, ctx: object) -> object:
    return h.import_service.create_import_job(  # type: ignore[arg-type]
        ctx, ImportEntityType.CUSTOMERS, "c.csv", _CUSTOMER_CSV, _CUSTOMER_MAPPING
    )


def _import_list(h: Harness, ctx: object) -> object:
    return h.import_service.list_jobs(ctx, PageRequest())  # type: ignore[arg-type]


def _customer_list(h: Harness, ctx: object) -> object:
    return h.customer_service.list_customers(ctx, CustomerFilter(), PageRequest())  # type: ignore[arg-type]


def _customer_stats(h: Harness, ctx: object) -> object:
    return h.customer_service.stats(ctx)  # type: ignore[arg-type]


def _feature_definitions(h: Harness, ctx: object) -> object:
    return h.feature_service.list_definitions(ctx)  # type: ignore[arg-type]


def _feature_compute(h: Harness, ctx: object) -> object:
    return h.feature_service.compute_features(ctx)  # type: ignore[arg-type]


def _feature_latest_run(h: Harness, ctx: object) -> object:
    return h.feature_service.latest_run_at(ctx)  # type: ignore[arg-type]


def _health_run(h: Harness, ctx: object) -> object:
    return h.health_service.run_scoring(ctx)  # type: ignore[arg-type]


def _health_distribution(h: Harness, ctx: object) -> object:
    return h.health_service.get_distribution(ctx)  # type: ignore[arg-type]


def _settings_get(h: Harness, ctx: object) -> object:
    return h.settings_service.get_settings(ctx)  # type: ignore[arg-type]


def _settings_update(h: Harness, ctx: object) -> object:
    from retainx.features.settings.schemas import UpdateHealthSettingsRequest

    return h.settings_service.update_health_settings(  # type: ignore[arg-type]
        ctx, UpdateHealthSettingsRequest(health_weights={"rfm": 1.0})
    )


def _segment_run(h: Harness, ctx: object) -> object:
    return h.segmentation_service.run_rfm(ctx)  # type: ignore[arg-type]


def _segment_stats(h: Harness, ctx: object) -> object:
    from retainx.domain.enums import SegmentScheme

    return h.segmentation_service.get_scheme_stats(ctx, SegmentScheme.RFM)  # type: ignore[arg-type]


GUARDED_CALLS: list[GuardedCall] = [
    ("OrganizationService.get_org", Permission.ORG_VIEW, _get_org),
    ("OrganizationService.update_org", Permission.ORG_MANAGE, _update_org),
    ("OrganizationService.list_users", Permission.ORG_MANAGE, _list_users),
    ("OrganizationService.invite_user", Permission.ORG_MANAGE, _invite_user),
    ("OrganizationService.set_user_role", Permission.ORG_MANAGE, _set_user_role),
    ("OrganizationService.deactivate_user", Permission.ORG_MANAGE, _deactivate_user),
    ("AuditService.list_page", Permission.AUDIT_VIEW, _list_audit),
    ("ImportService.preview", Permission.DATA_IMPORT, _import_preview),
    ("ImportService.create_import_job", Permission.DATA_IMPORT, _import_create),
    ("ImportService.list_jobs", Permission.DATA_IMPORT, _import_list),
    ("CustomerService.list_customers", Permission.CUSTOMER_VIEW, _customer_list),
    ("CustomerService.stats", Permission.CUSTOMER_VIEW, _customer_stats),
    ("FeatureEngineeringService.list_definitions", Permission.FEATURE_VIEW, _feature_definitions),
    ("FeatureEngineeringService.compute_features", Permission.FEATURE_COMPUTE, _feature_compute),
    ("FeatureEngineeringService.latest_run_at", Permission.FEATURE_VIEW, _feature_latest_run),
    ("HealthService.run_scoring", Permission.HEALTH_COMPUTE, _health_run),
    ("HealthService.get_distribution", Permission.HEALTH_VIEW, _health_distribution),
    ("SettingsService.get_settings", Permission.SETTINGS_VIEW, _settings_get),
    ("SettingsService.update_health_settings", Permission.SETTINGS_MANAGE, _settings_update),
    ("SegmentationService.run_rfm", Permission.SEGMENT_COMPUTE, _segment_run),
    ("SegmentationService.get_scheme_stats", Permission.SEGMENT_VIEW, _segment_stats),
]


def test_matrix_matches_architecture_document() -> None:
    """Section 17.3, verbatim."""
    assert PERMISSION_MATRIX[Permission.ORG_VIEW] == frozenset(Role)
    assert PERMISSION_MATRIX[Permission.ORG_MANAGE] == frozenset({Role.ADMIN})
    assert PERMISSION_MATRIX[Permission.AUDIT_VIEW] == frozenset({Role.ADMIN})
    assert PERMISSION_MATRIX[Permission.CUSTOMER_VIEW] == frozenset(Role)
    assert PERMISSION_MATRIX[Permission.DATA_IMPORT] == frozenset({Role.ADMIN, Role.ANALYST})
    assert PERMISSION_MATRIX[Permission.FEATURE_VIEW] == frozenset(Role)
    assert PERMISSION_MATRIX[Permission.FEATURE_COMPUTE] == frozenset({Role.ADMIN, Role.ANALYST})
    assert PERMISSION_MATRIX[Permission.HEALTH_VIEW] == frozenset(Role)
    assert PERMISSION_MATRIX[Permission.HEALTH_COMPUTE] == frozenset({Role.ADMIN, Role.ANALYST})
    assert PERMISSION_MATRIX[Permission.SETTINGS_VIEW] == frozenset(Role)
    assert PERMISSION_MATRIX[Permission.SETTINGS_MANAGE] == frozenset({Role.ADMIN})
    assert PERMISSION_MATRIX[Permission.SEGMENT_VIEW] == frozenset(Role)
    assert PERMISSION_MATRIX[Permission.SEGMENT_COMPUTE] == frozenset({Role.ADMIN, Role.ANALYST})


def test_every_permission_is_in_the_matrix() -> None:
    """Deny-by-default only works if no permission is silently unmapped."""
    assert set(PERMISSION_MATRIX) == set(Permission)


@pytest.mark.parametrize(
    ("label", "permission", "invoke"), GUARDED_CALLS, ids=lambda v: v if isinstance(v, str) else ""
)
@pytest.mark.parametrize("role", list(Role))
def test_guarded_method_respects_matrix(
    label: str, permission: Permission, invoke: Callable[[Harness, object], object], role: Role
) -> None:
    harness = Harness()
    org = harness.seed_org()
    harness.last_org = org
    actor = harness.seed_member(org, role=role)
    ctx = harness.ctx_for(actor)

    if role in PERMISSION_MATRIX[permission]:
        invoke(harness, ctx)  # must not raise PermissionDeniedError
        assert not harness.audit_repo.has_action(org.id, "permission.denied")
    else:
        with pytest.raises(PermissionDeniedError):
            invoke(harness, ctx)
        assert harness.audit_repo.has_action(
            org.id, "permission.denied"
        ), f"{label}: denial for role={role.value} must be audit-logged (FR-RBAC-03)"
