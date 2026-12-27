"""ChurnService: training, versioning, promotion, RBAC (FR-CP-01/05/07)."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from retainx.core.exceptions import InsufficientDataError, NotFoundError, PermissionDeniedError
from retainx.domain.entities import FeatureSnapshot
from retainx.domain.enums import CustomerStatus, ModelStatus, Role
from retainx.domain.read_models import CustomerUpsert
from retainx.features.churn.schemas import TrainRequest
from tests.factories import FIXED_NOW
from tests.harness import Harness

_CUTOFF = FIXED_NOW - timedelta(days=200)
_CHURN_DATE = (FIXED_NOW - timedelta(days=170)).date()


@pytest.fixture()
def harness() -> Harness:
    return Harness()


@pytest.fixture()
def analyst_ctx(harness: Harness):  # noqa: ANN202
    org = harness.seed_org()
    return harness.ctx_for(harness.seed_member(org, role=Role.ANALYST))


def _seed_labeled(harness: Harness, org_id, total: int = 60) -> None:  # noqa: ANN001
    """Seed customers + as-of feature snapshots with a clear churn signal.

    Positives (~1/3, spread across time so every split block has both classes)
    churn inside the 90-day window; negatives never churn.
    """
    for i in range(total):
        positive = i % 3 == 0
        ext = f"C{i}"
        harness.customers.upsert_batch(
            org_id,
            [
                CustomerUpsert(
                    external_customer_id=ext,
                    name=ext,
                    mrr=Decimal("100"),
                    status=CustomerStatus.CHURNED if positive else CustomerStatus.ACTIVE,
                    churned_at=_CHURN_DATE if positive else None,
                )
            ],
        )
        cid = harness.customers.get_by_external_id(org_id, ext).id  # type: ignore[union-attr]
        features = {
            "recency_days": (300.0 if positive else 10.0) + i * 0.01,
            "usage_events_30d": 1.0 if positive else 40.0,
            "frequency_365d": 1.0 if positive else 12.0,
            "mrr": 100.0,
        }
        harness.feature_snapshots.add(
            FeatureSnapshot(
                id=uuid4(),
                org_id=org_id,
                customer_id=cid,
                feature_set_version="fs_v1",
                computed_at=_CUTOFF + timedelta(hours=i),
                features=features,
            )
        )


class TestTraining:
    def test_train_registers_staging_model(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        _seed_labeled(harness, analyst_ctx.org_id)
        model = harness.churn_service.train_model(analyst_ctx, TrainRequest())

        assert model.version == 1
        assert model.status is ModelStatus.STAGING
        assert model.is_production is False
        assert model.training_rows == 60
        assert model.horizon_days == 90
        assert 0.0 <= model.metrics.roc_auc <= 1.0
        assert model.algorithm in ("logistic_regression", "gradient_boosted_trees")
        # Audit + artifact side effects.
        assert harness.audit_repo.has_action(analyst_ctx.org_id, "model.trained")
        assert any("/models/" in path for _org, path in harness.file_store.files)

    def test_training_notifies_admins_and_analysts(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        """FR-NOT-01: a completed training run notifies Admin/Analyst (the
        personas who act on it), not Campaign Manager/Executive/Read-only."""
        org = harness.orgs.get(analyst_ctx.org_id)
        admin = harness.seed_member(org, role=Role.ADMIN)
        campaign_manager = harness.seed_member(org, role=Role.CAMPAIGN_MANAGER)
        _seed_labeled(harness, analyst_ctx.org_id)

        harness.churn_service.train_model(analyst_ctx, TrainRequest())

        admin_ctx = harness.ctx_for(admin)
        cm_ctx = harness.ctx_for(campaign_manager)
        assert harness.notification_service.unread_count(admin_ctx) == 1
        assert harness.notification_service.unread_count(analyst_ctx) == 1
        assert harness.notification_service.unread_count(cm_ctx) == 0

    def test_clear_signal_passes_quality_gate(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        _seed_labeled(harness, analyst_ctx.org_id)
        model = harness.churn_service.train_model(analyst_ctx, TrainRequest())
        assert model.metrics.passed_quality_gate is True

    def test_insufficient_data_raises(self, harness: Harness, analyst_ctx) -> None:  # noqa: ANN001
        with pytest.raises(InsufficientDataError):
            harness.churn_service.train_model(analyst_ctx, TrainRequest())

    def test_second_training_increments_version(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        _seed_labeled(harness, analyst_ctx.org_id)
        first = harness.churn_service.train_model(analyst_ctx, TrainRequest())
        second = harness.churn_service.train_model(analyst_ctx, TrainRequest())
        assert (first.version, second.version) == (1, 2)

    def test_reproducible_training_data_hash(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        _seed_labeled(harness, analyst_ctx.org_id)
        a = harness.churn_service.train_model(analyst_ctx, TrainRequest(seed=42))
        b = harness.churn_service.train_model(analyst_ctx, TrainRequest(seed=42))
        # Same data + horizon -> identical hash and identical headline metric.
        assert a.training_data_hash == b.training_data_hash
        assert a.metrics.roc_auc == b.metrics.roc_auc


class TestPromotion:
    def test_promote_sets_production_and_archives_incumbent(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        _seed_labeled(harness, analyst_ctx.org_id)
        v1 = harness.churn_service.train_model(analyst_ctx, TrainRequest())
        v2 = harness.churn_service.train_model(analyst_ctx, TrainRequest())

        harness.churn_service.promote_model(analyst_ctx, v1.id)
        harness.churn_service.promote_model(analyst_ctx, v2.id)

        models = {m.version: m for m in harness.churn_service.list_models(analyst_ctx)}
        assert models[2].status is ModelStatus.PRODUCTION
        assert models[2].is_production is True
        assert models[1].status is ModelStatus.ARCHIVED  # exactly one production
        assert harness.audit_repo.has_action(analyst_ctx.org_id, "model.promoted")

    def test_promote_is_idempotent(self, harness: Harness, analyst_ctx) -> None:  # noqa: ANN001
        _seed_labeled(harness, analyst_ctx.org_id)
        model = harness.churn_service.train_model(analyst_ctx, TrainRequest())
        harness.churn_service.promote_model(analyst_ctx, model.id)
        again = harness.churn_service.promote_model(analyst_ctx, model.id)
        assert again.is_production is True

    def test_promote_unknown_model_raises(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        with pytest.raises(NotFoundError):
            harness.churn_service.promote_model(analyst_ctx, uuid4())


class TestReadsAndGuards:
    def test_list_and_get(self, harness: Harness, analyst_ctx) -> None:  # noqa: ANN001
        _seed_labeled(harness, analyst_ctx.org_id)
        trained = harness.churn_service.train_model(analyst_ctx, TrainRequest())
        listed = harness.churn_service.list_models(analyst_ctx)
        assert [m.version for m in listed] == [1]
        fetched = harness.churn_service.get_model(analyst_ctx, trained.id)
        assert fetched.id == trained.id

    def test_get_unknown_raises(self, harness: Harness, analyst_ctx) -> None:  # noqa: ANN001
        with pytest.raises(NotFoundError):
            harness.churn_service.get_model(analyst_ctx, uuid4())

    def test_readonly_cannot_train_or_promote(self, harness: Harness) -> None:
        org = harness.seed_org()
        ro = harness.ctx_for(harness.seed_member(org, role=Role.READONLY))
        with pytest.raises(PermissionDeniedError):
            harness.churn_service.train_model(ro, TrainRequest())
        with pytest.raises(PermissionDeniedError):
            harness.churn_service.promote_model(ro, uuid4())
        assert harness.audit_repo.has_action(org.id, "permission.denied")

    def test_view_allowed_for_every_role(self, harness: Harness) -> None:
        org = harness.seed_org()
        for role in Role:
            ctx = harness.ctx_for(harness.seed_member(org, role=role))
            assert harness.churn_service.list_models(ctx) == []
