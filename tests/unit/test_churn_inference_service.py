"""ChurnScoringService: batch/individual inference, idempotency, RBAC (FR-CP-02)."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from retainx.core.exceptions import (
    IncompatibleFeatureSetError,
    NoProductionModelError,
    NotFoundError,
    PermissionDeniedError,
)
from retainx.domain.entities import FeatureSnapshot
from retainx.domain.enums import CustomerStatus, Role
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


def _add_snapshot(
    harness: Harness, org_id, customer_id, *, fsv="fs_v1", offset=0, positive=False
):  # noqa: ANN001, ANN202
    harness.feature_snapshots.add(
        FeatureSnapshot(
            id=uuid4(),
            org_id=org_id,
            customer_id=customer_id,
            feature_set_version=fsv,
            computed_at=_CUTOFF + timedelta(hours=offset),
            features={
                "recency_days": (300.0 if positive else 10.0),
                "usage_events_30d": 1.0 if positive else 40.0,
                "frequency_365d": 1.0 if positive else 12.0,
            },
        )
    )


def _seed_train_promote(harness: Harness, org_id, total: int = 60) -> None:  # noqa: ANN001
    """Seed labeled customers + snapshots, train a churn model, promote it."""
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
        _add_snapshot(harness, org_id, cid, offset=i, positive=positive)
    # Train (analyst) + promote via the training service.
    admin = harness.ctx_for(harness.seed_member(harness.orgs.get(org_id), role=Role.ADMIN))  # type: ignore[arg-type]
    model = harness.churn_service.train_model(admin, TrainRequest())
    harness.churn_service.promote_model(admin, model.id)


class TestBatchScoring:
    def test_score_all_without_model_raises(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        with pytest.raises(NoProductionModelError):
            harness.churn_scoring_service.score_all(analyst_ctx)

    def test_score_all_scores_every_customer(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        _seed_train_promote(harness, analyst_ctx.org_id)
        run = harness.churn_scoring_service.score_all(analyst_ctx)
        assert run.customers_scored == 60
        assert run.skipped_incompatible == 0
        assert run.model_version == 1
        assert run.feature_set_version == "fs_v1"
        assert len(harness.churn_predictions.rows) == 60
        assert harness.audit_repo.has_action(analyst_ctx.org_id, "predictions.computed")
        # Every prediction is a self-describing record.
        sample = harness.churn_predictions.rows[0]
        assert sample.model_version == 1
        assert sample.feature_set_version == "fs_v1"
        assert 0 <= float(sample.probability) <= 1

    def test_rescore_is_idempotent(self, harness: Harness, analyst_ctx) -> None:  # noqa: ANN001
        _seed_train_promote(harness, analyst_ctx.org_id)
        harness.churn_scoring_service.score_all(analyst_ctx)
        run2 = harness.churn_scoring_service.score_all(analyst_ctx)
        # Nothing changed -> nobody rescored, no new rows.
        assert run2.customers_scored == 0
        assert run2.skipped_unchanged == 60
        assert len(harness.churn_predictions.rows) == 60

    def test_newer_snapshot_triggers_rescore(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        _seed_train_promote(harness, analyst_ctx.org_id)
        harness.churn_scoring_service.score_all(analyst_ctx)
        # A newer snapshot for one customer -> only that customer is rescored.
        customer = harness.customers.get_by_external_id(analyst_ctx.org_id, "C0")
        _add_snapshot(harness, analyst_ctx.org_id, customer.id, offset=10_000)  # type: ignore[union-attr]
        run = harness.churn_scoring_service.score_all(analyst_ctx)
        assert run.customers_scored == 1
        assert run.skipped_unchanged == 59

    def test_incompatible_feature_set_is_skipped(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        _seed_train_promote(harness, analyst_ctx.org_id)
        harness.customers.upsert_batch(
            analyst_ctx.org_id,
            [CustomerUpsert(external_customer_id="FUT", name="Fut", mrr=Decimal("100"))],
        )
        future = harness.customers.get_by_external_id(analyst_ctx.org_id, "FUT")
        _add_snapshot(harness, analyst_ctx.org_id, future.id, fsv="fs_v2", offset=5)  # type: ignore[union-attr]
        run = harness.churn_scoring_service.score_all(analyst_ctx)
        assert run.skipped_incompatible == 1
        # The incompatible customer got no prediction.
        assert harness.churn_scoring_service.get_latest_prediction(analyst_ctx, future.id) is None  # type: ignore[union-attr]


class TestIndividualAndReads:
    def test_score_customer(self, harness: Harness, analyst_ctx) -> None:  # noqa: ANN001
        _seed_train_promote(harness, analyst_ctx.org_id)
        customer = harness.customers.get_by_external_id(analyst_ctx.org_id, "C0")
        dto = harness.churn_scoring_service.score_customer(analyst_ctx, customer.id)  # type: ignore[union-attr]
        assert 0.0 <= dto.probability <= 1.0
        assert dto.model_version == 1

    def test_score_unknown_customer_raises(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        _seed_train_promote(harness, analyst_ctx.org_id)
        with pytest.raises(NotFoundError):
            harness.churn_scoring_service.score_customer(analyst_ctx, uuid4())

    def test_score_customer_without_snapshot_raises(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        _seed_train_promote(harness, analyst_ctx.org_id)
        harness.customers.upsert_batch(
            analyst_ctx.org_id,
            [CustomerUpsert(external_customer_id="NOSNAP", name="No", mrr=Decimal("100"))],
        )
        nosnap = harness.customers.get_by_external_id(analyst_ctx.org_id, "NOSNAP")
        with pytest.raises(NotFoundError):
            harness.churn_scoring_service.score_customer(analyst_ctx, nosnap.id)  # type: ignore[union-attr]

    def test_score_customer_incompatible_raises(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        _seed_train_promote(harness, analyst_ctx.org_id)
        harness.customers.upsert_batch(
            analyst_ctx.org_id,
            [CustomerUpsert(external_customer_id="V2", name="V2", mrr=Decimal("100"))],
        )
        v2 = harness.customers.get_by_external_id(analyst_ctx.org_id, "V2")
        _add_snapshot(harness, analyst_ctx.org_id, v2.id, fsv="fs_v2", offset=5)  # type: ignore[union-attr]
        with pytest.raises(IncompatibleFeatureSetError):
            harness.churn_scoring_service.score_customer(analyst_ctx, v2.id)  # type: ignore[union-attr]

    def test_latest_and_history(self, harness: Harness, analyst_ctx) -> None:  # noqa: ANN001
        _seed_train_promote(harness, analyst_ctx.org_id)
        customer = harness.customers.get_by_external_id(analyst_ctx.org_id, "C0")
        harness.churn_scoring_service.score_customer(analyst_ctx, customer.id)  # type: ignore[union-attr]
        harness.churn_scoring_service.score_customer(analyst_ctx, customer.id)  # type: ignore[union-attr]
        latest = harness.churn_scoring_service.get_latest_prediction(analyst_ctx, customer.id)  # type: ignore[union-attr]
        history = harness.churn_scoring_service.get_prediction_history(analyst_ctx, customer.id)  # type: ignore[union-attr]
        assert latest is not None
        assert len(history) == 2  # preserved, not overwritten

    def test_summary(self, harness: Harness, analyst_ctx) -> None:  # noqa: ANN001
        _seed_train_promote(harness, analyst_ctx.org_id)
        harness.churn_scoring_service.score_all(analyst_ctx)
        summary = harness.churn_scoring_service.get_summary(analyst_ctx)
        assert summary.total_customers_scored == 60
        assert sum(summary.by_band.values()) == 60
        assert summary.serving_model is not None
        assert summary.serving_model.version == 1
        assert summary.last_run_at is not None
        assert len(summary.at_risk) > 0
        # At-risk queue is sorted by probability descending.
        probs = [c.probability for c in summary.at_risk]
        assert probs == sorted(probs, reverse=True)


class TestGuards:
    def test_readonly_cannot_score(self, harness: Harness) -> None:
        org = harness.seed_org()
        ro = harness.ctx_for(harness.seed_member(org, role=Role.READONLY))
        with pytest.raises(PermissionDeniedError):
            harness.churn_scoring_service.score_all(ro)
        with pytest.raises(PermissionDeniedError):
            harness.churn_scoring_service.score_customer(ro, uuid4())
        assert harness.audit_repo.has_action(org.id, "permission.denied")

    def test_view_allowed_for_every_role(self, harness: Harness) -> None:
        org = harness.seed_org()
        for role in Role:
            ctx = harness.ctx_for(harness.seed_member(org, role=role))
            summary = harness.churn_scoring_service.get_summary(ctx)
            assert summary.total_customers_scored == 0
