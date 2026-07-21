"""SettingsService: view/edit health config, validation, RBAC (FR-SET-01, FR-CH-02)."""

from __future__ import annotations

import pytest

from retainx.core.exceptions import PermissionDeniedError, ValidationError
from retainx.domain.enums import Role
from retainx.features.health.defaults import DEFAULT_THRESHOLDS, DEFAULT_WEIGHTS
from retainx.features.settings.schemas import UpdateHealthSettingsRequest
from tests.harness import Harness


@pytest.fixture()
def harness() -> Harness:
    return Harness()


@pytest.fixture()
def admin_ctx(harness: Harness):  # noqa: ANN202
    org = harness.seed_org()
    return harness.ctx_for(harness.seed_member(org, role=Role.ADMIN))


def test_defaults_when_no_row(harness: Harness) -> None:
    org = harness.seed_org()
    ctx = harness.ctx_for(harness.seed_member(org, role=Role.READONLY))
    dto = harness.settings_service.get_settings(ctx)
    assert dto.health_weights == {k: float(v) for k, v in DEFAULT_WEIGHTS.items()}
    assert dto.health_thresholds == {k: float(v) for k, v in DEFAULT_THRESHOLDS.items()}


def test_update_weights_persists_and_audits(harness: Harness, admin_ctx) -> None:  # noqa: ANN001
    weights = {"rfm": 2.0, "engagement": 3.0}
    dto = harness.settings_service.update_health_settings(
        admin_ctx, UpdateHealthSettingsRequest(health_weights=weights)
    )
    # Stored weights merge over defaults, so both overrides and defaults appear.
    assert dto.health_weights["rfm"] == 2.0
    assert dto.health_weights["engagement"] == 3.0
    assert dto.health_weights["nps"] == float(DEFAULT_WEIGHTS["nps"])
    assert harness.audit_repo.has_action(admin_ctx.org_id, "settings.updated")
    # A second read reflects the change.
    assert harness.settings_service.get_settings(admin_ctx).health_weights["rfm"] == 2.0


def test_update_thresholds(harness: Harness, admin_ctx) -> None:  # noqa: ANN001
    dto = harness.settings_service.update_health_settings(
        admin_ctx,
        UpdateHealthSettingsRequest(
            health_thresholds={"healthy": 80.0, "warning": 55.0, "high_risk": 30.0}
        ),
    )
    assert dto.health_thresholds["healthy"] == 80.0


class TestValidation:
    def test_unknown_pillar_rejected(self, harness: Harness, admin_ctx) -> None:  # noqa: ANN001
        with pytest.raises(ValidationError, match="Unknown health pillars"):
            harness.settings_service.update_health_settings(
                admin_ctx, UpdateHealthSettingsRequest(health_weights={"made_up": 1.0})
            )

    def test_negative_weight_rejected(self, harness: Harness, admin_ctx) -> None:  # noqa: ANN001
        with pytest.raises(ValidationError, match="non-negative"):
            harness.settings_service.update_health_settings(
                admin_ctx, UpdateHealthSettingsRequest(health_weights={"rfm": -1.0})
            )

    def test_all_zero_weights_rejected(self, harness: Harness, admin_ctx) -> None:  # noqa: ANN001
        with pytest.raises(ValidationError, match="positive"):
            harness.settings_service.update_health_settings(
                admin_ctx, UpdateHealthSettingsRequest(health_weights={"rfm": 0.0})
            )

    def test_threshold_ordering_enforced(self, harness: Harness, admin_ctx) -> None:  # noqa: ANN001
        with pytest.raises(ValidationError, match="healthy > warning > high_risk"):
            harness.settings_service.update_health_settings(
                admin_ctx,
                UpdateHealthSettingsRequest(
                    health_thresholds={"healthy": 40.0, "warning": 50.0, "high_risk": 25.0}
                ),
            )

    def test_empty_update_rejected(self, harness: Harness, admin_ctx) -> None:  # noqa: ANN001
        with pytest.raises(ValidationError, match="Nothing"):
            harness.settings_service.update_health_settings(
                admin_ctx, UpdateHealthSettingsRequest()
            )


def test_non_admin_cannot_update(harness: Harness) -> None:
    org = harness.seed_org()
    analyst = harness.ctx_for(harness.seed_member(org, role=Role.ANALYST))
    with pytest.raises(PermissionDeniedError):
        harness.settings_service.update_health_settings(
            analyst, UpdateHealthSettingsRequest(health_weights={"rfm": 1.0})
        )
    assert harness.audit_repo.has_action(org.id, "permission.denied")


def test_any_role_can_view(harness: Harness) -> None:
    org = harness.seed_org()
    for role in Role:
        ctx = harness.ctx_for(harness.seed_member(org, role=role))
        harness.settings_service.get_settings(ctx)  # must not raise
