"""HealthService orchestration: run, distribution, per-customer, RBAC (FR-CH)."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from retainx.core.exceptions import NotFoundError, PermissionDeniedError
from retainx.domain.entities import FeatureSnapshot
from retainx.domain.enums import HealthBand, HealthPillar, Role
from retainx.domain.read_models import CustomerUpsert
from retainx.features.settings.schemas import UpdateHealthSettingsRequest
from tests.harness import Harness


def _only(pillar: HealthPillar) -> dict[str, float]:
    """Full weight dict putting all weight on one pillar (updates merge over
    defaults, so every pillar must be specified to isolate one)."""
    weights = {p.value: 0.0 for p in HealthPillar}
    weights[pillar.value] = 1.0
    return weights


@pytest.fixture()
def harness() -> Harness:
    return Harness()


@pytest.fixture()
def analyst_ctx(harness: Harness):  # noqa: ANN202
    org = harness.seed_org()
    return harness.ctx_for(harness.seed_member(org, role=Role.ANALYST))


def _seed_customer(harness: Harness, org_id: UUID, ext: str = "C1") -> UUID:
    harness.customers.upsert_batch(
        org_id, [CustomerUpsert(external_customer_id=ext, name=ext, mrr=Decimal("100"))]
    )
    customer = harness.customers.get_by_external_id(org_id, ext)
    assert customer is not None
    return customer.id


def _seed_features(
    harness: Harness, org_id: UUID, customer_id: UUID, features: dict
) -> None:  # noqa: ANN001
    harness.feature_snapshots.add(
        FeatureSnapshot(
            id=uuid4(),
            org_id=org_id,
            customer_id=customer_id,
            feature_set_version="fs_v1",
            computed_at=harness.clock.now(),
            features=features,
        )
    )


_HEALTHY_FEATURES = {
    "recency_days": 0.0,
    "frequency_365d": 12.0,
    "frequency_90d": 3.0,
    "usage_events_30d": 30.0,
    "active_days_ratio_30d": 1.0,
    "days_since_last_login": 0.0,
    "mrr": 100.0,
    "last_nps": 10.0,
    "tenure_months": 24.0,
    "months_to_contract_end": 12.0,
}


class TestRun:
    def test_scores_customer_with_features(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        cid = _seed_customer(harness, analyst_ctx.org_id)
        _seed_features(harness, analyst_ctx.org_id, cid, _HEALTHY_FEATURES)

        result = harness.health_service.run_scoring(analyst_ctx)
        assert result.customers_scored == 1
        assert result.customers_without_features == 0
        assert harness.audit_repo.has_action(analyst_ctx.org_id, "health.computed")

        health = harness.health_service.get_customer_health(analyst_ctx, cid)
        assert health.score == 100.0
        assert health.band is HealthBand.HEALTHY
        assert len(health.pillar_breakdown) == 9

    def test_customer_without_features_is_skipped(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        _seed_customer(harness, analyst_ctx.org_id, "C1")  # no feature snapshot
        result = harness.health_service.run_scoring(analyst_ctx)
        assert result.customers_scored == 0
        assert result.customers_without_features == 1

    def test_distribution_counts_bands(self, harness: Harness, analyst_ctx) -> None:  # noqa: ANN001
        healthy = _seed_customer(harness, analyst_ctx.org_id, "H")
        _seed_features(harness, analyst_ctx.org_id, healthy, _HEALTHY_FEATURES)
        poor = _seed_customer(harness, analyst_ctx.org_id, "P")
        _seed_features(harness, analyst_ctx.org_id, poor, {"recency_days": 365.0, "mrr": 100.0})

        harness.health_service.run_scoring(analyst_ctx)
        dist = harness.health_service.get_distribution(analyst_ctx)
        assert dist.total == 2
        assert dist.by_band.get("healthy") == 1
        assert dist.computed_at is not None

    def test_readonly_cannot_run(self, harness: Harness) -> None:
        org = harness.seed_org()
        ro = harness.ctx_for(harness.seed_member(org, role=Role.READONLY))
        with pytest.raises(PermissionDeniedError):
            harness.health_service.run_scoring(ro)
        assert harness.audit_repo.has_action(org.id, "permission.denied")


class TestWeightRecompute:
    def test_weights_change_the_score(self, harness: Harness, analyst_ctx) -> None:  # noqa: ANN001
        cid = _seed_customer(harness, analyst_ctx.org_id)
        # rfm high, nps low.
        _seed_features(
            harness,
            analyst_ctx.org_id,
            cid,
            {"recency_days": 0.0, "frequency_365d": 12.0, "last_nps": 0.0, "mrr": 100.0},
        )
        admin = harness.ctx_for(harness.seed_member(harness.last_org, role=Role.ADMIN))
        # Weight everything on nps (low pillar).
        harness.settings_service.update_health_settings(
            admin, UpdateHealthSettingsRequest(health_weights=_only(HealthPillar.NPS))
        )
        harness.health_service.run_scoring(analyst_ctx)
        nps_weighted = harness.health_service.get_customer_health(analyst_ctx, cid).score

        # Re-weight everything on rfm (high pillar) and rerun.
        harness.settings_service.update_health_settings(
            admin, UpdateHealthSettingsRequest(health_weights=_only(HealthPillar.RFM))
        )
        harness.health_service.run_scoring(analyst_ctx)
        rfm_weighted = harness.health_service.get_customer_health(analyst_ctx, cid).score

        assert nps_weighted == 0.0
        assert rfm_weighted == 100.0


class TestReads:
    def test_history_is_recent_first(self, harness: Harness, analyst_ctx) -> None:  # noqa: ANN001
        cid = _seed_customer(harness, analyst_ctx.org_id)
        _seed_features(harness, analyst_ctx.org_id, cid, _HEALTHY_FEATURES)
        harness.health_service.run_scoring(analyst_ctx)
        harness.clock.advance(timedelta(days=1))
        harness.health_service.run_scoring(analyst_ctx)

        history = harness.health_service.get_history(analyst_ctx, cid)
        assert len(history) == 2
        assert history[0].computed_at > history[1].computed_at

    def test_get_health_missing_customer(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        with pytest.raises(NotFoundError):
            harness.health_service.get_customer_health(analyst_ctx, uuid4())

    def test_get_health_no_score_yet(self, harness: Harness, analyst_ctx) -> None:  # noqa: ANN001
        cid = _seed_customer(harness, analyst_ctx.org_id)
        with pytest.raises(NotFoundError):
            harness.health_service.get_customer_health(analyst_ctx, cid)

    def test_view_allowed_for_every_role(self, harness: Harness) -> None:
        org = harness.seed_org()
        for role in Role:
            ctx = harness.ctx_for(harness.seed_member(org, role=role))
            harness.health_service.get_distribution(ctx)  # must not raise
