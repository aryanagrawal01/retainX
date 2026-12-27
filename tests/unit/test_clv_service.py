"""ClvService: training/registry (mirrors ChurnService) plus batch/per-customer
CLV prediction with heuristic cold-start fallback (FR-CLV)."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from retainx.core.exceptions import InsufficientDataError, NotFoundError, PermissionDeniedError
from retainx.domain.entities import ChurnPrediction, FeatureSnapshot
from retainx.domain.enums import ModelStatus, RiskBand, Role
from retainx.domain.read_models import CustomerUpsert
from retainx.features.clv.schemas import ClvTrainRequest
from tests.factories import FIXED_NOW
from tests.harness import Harness

_CUTOFF = FIXED_NOW - timedelta(days=400)  # forward-365d window fully elapsed


@pytest.fixture()
def harness() -> Harness:
    return Harness()


@pytest.fixture()
def analyst_ctx(harness: Harness):  # noqa: ANN201
    org = harness.seed_org()
    return harness.ctx_for(harness.seed_member(org, role=Role.ANALYST))


def _seed_clv_labeled(harness: Harness, org_id: UUID, total: int = 45) -> None:
    for i in range(total):
        ext = f"CLV{i}"
        harness.customers.upsert_batch(
            org_id, [CustomerUpsert(external_customer_id=ext, name=ext, mrr=Decimal("100"))]
        )
        customer = harness.customers.get_by_external_id(org_id, ext)
        assert customer is not None
        computed_at = _CUTOFF + timedelta(hours=i)
        harness.feature_snapshots.add(
            FeatureSnapshot(
                id=uuid4(),
                org_id=org_id,
                customer_id=customer.id,
                feature_set_version="fs_v1",
                computed_at=computed_at,
                features={"mrr": 100.0, "recency_days": 10.0 + i * 0.1},
            )
        )
        harness.clv_training_data.add_revenue_event(
            org_id, customer.id, computed_at + timedelta(days=30), Decimal("100")
        )


def _seed_scoreable_customer(
    harness: Harness, org_id: UUID, ext: str = "SC", probability: str = "0.30"
) -> UUID:
    """A customer with a feature snapshot and a (directly-seeded) churn
    prediction — the minimum ClvService.predict_all needs to score someone."""
    harness.customers.upsert_batch(
        org_id, [CustomerUpsert(external_customer_id=ext, name=ext, mrr=Decimal("100"))]
    )
    customer = harness.customers.get_by_external_id(org_id, ext)
    assert customer is not None
    harness.feature_snapshots.add(
        FeatureSnapshot(
            id=uuid4(),
            org_id=org_id,
            customer_id=customer.id,
            feature_set_version="fs_v1",
            computed_at=FIXED_NOW,
            features={"mrr": 100.0, "recency_days": 10.0},
        )
    )
    harness.churn_predictions.add(
        ChurnPrediction(
            id=uuid4(),
            org_id=org_id,
            customer_id=customer.id,
            model_id=uuid4(),
            model_version=1,
            feature_set_version="fs_v1",
            feature_snapshot_id=uuid4(),
            scoring_run_id=uuid4(),
            predicted_at=FIXED_NOW,
            probability=Decimal(probability),
            predicted_churn=False,
            risk_band=RiskBand.MEDIUM,
            prediction_metadata={},
        )
    )
    return customer.id


class TestTraining:
    def test_train_registers_staging_model(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        _seed_clv_labeled(harness, analyst_ctx.org_id)
        model = harness.clv_service.train_model(analyst_ctx, ClvTrainRequest())
        assert model.version == 1
        assert model.status is ModelStatus.STAGING
        assert model.is_production is False
        assert model.training_rows == 45
        assert harness.audit_repo.has_action(analyst_ctx.org_id, "clv.computed")

    def test_insufficient_data_raises(self, harness: Harness, analyst_ctx) -> None:  # noqa: ANN001
        with pytest.raises(InsufficientDataError):
            harness.clv_service.train_model(analyst_ctx, ClvTrainRequest())

    def test_second_training_increments_version(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        _seed_clv_labeled(harness, analyst_ctx.org_id)
        first = harness.clv_service.train_model(analyst_ctx, ClvTrainRequest())
        second = harness.clv_service.train_model(analyst_ctx, ClvTrainRequest())
        assert (first.version, second.version) == (1, 2)


class TestPromotion:
    def test_promote_sets_production_and_archives_incumbent(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        _seed_clv_labeled(harness, analyst_ctx.org_id)
        v1 = harness.clv_service.train_model(analyst_ctx, ClvTrainRequest())
        v2 = harness.clv_service.train_model(analyst_ctx, ClvTrainRequest())
        harness.clv_service.promote_model(analyst_ctx, v1.id)
        harness.clv_service.promote_model(analyst_ctx, v2.id)
        models = {m.version: m for m in harness.clv_service.list_models(analyst_ctx)}
        assert models[2].status is ModelStatus.PRODUCTION
        assert models[1].status is ModelStatus.ARCHIVED

    def test_promote_unknown_model_raises(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        with pytest.raises(NotFoundError):
            harness.clv_service.promote_model(analyst_ctx, uuid4())


class TestPrediction:
    def test_predict_all_without_production_model_uses_heuristic(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        _seed_scoreable_customer(harness, analyst_ctx.org_id)
        run = harness.clv_service.predict_all(analyst_ctx)
        assert run.customers_scored == 1
        assert run.scored_with_heuristic == 1
        assert run.scored_with_model == 0
        assert len(harness.clv_predictions.rows) == 1
        assert harness.clv_predictions.rows[0].method == "heuristic"

    def test_predict_all_skips_customers_without_churn_prediction(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        harness.customers.upsert_batch(
            analyst_ctx.org_id,
            [CustomerUpsert(external_customer_id="NOCHURN", name="NC", mrr=Decimal("100"))],
        )
        customer = harness.customers.get_by_external_id(analyst_ctx.org_id, "NOCHURN")
        assert customer is not None
        harness.feature_snapshots.add(
            FeatureSnapshot(
                id=uuid4(),
                org_id=analyst_ctx.org_id,
                customer_id=customer.id,
                feature_set_version="fs_v1",
                computed_at=FIXED_NOW,
                features={"mrr": 100.0},
            )
        )
        run = harness.clv_service.predict_all(analyst_ctx)
        assert run.customers_scored == 0

    def test_get_clv_and_top_by_retention_value(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        cust_id = _seed_scoreable_customer(harness, analyst_ctx.org_id, probability="0.60")
        harness.clv_service.predict_all(analyst_ctx)

        clv = harness.clv_service.get_clv(analyst_ctx, cust_id)
        assert clv is not None
        assert clv.method == "heuristic"
        assert clv.retention_value > 0

        top = harness.clv_service.get_top_by_retention_value(analyst_ctx)
        assert len(top) == 1
        assert top[0].customer_id == cust_id

    def test_get_clv_unknown_customer_raises(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        with pytest.raises(NotFoundError):
            harness.clv_service.get_clv(analyst_ctx, uuid4())

    def test_get_clv_without_prediction_returns_none(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        harness.customers.upsert_batch(
            analyst_ctx.org_id,
            [CustomerUpsert(external_customer_id="NP", name="NP", mrr=Decimal("100"))],
        )
        customer = harness.customers.get_by_external_id(analyst_ctx.org_id, "NP")
        assert customer is not None
        assert harness.clv_service.get_clv(analyst_ctx, customer.id) is None


class TestGuards:
    def test_readonly_cannot_train_promote_or_predict(self, harness: Harness) -> None:
        org = harness.seed_org()
        ro = harness.ctx_for(harness.seed_member(org, role=Role.READONLY))
        with pytest.raises(PermissionDeniedError):
            harness.clv_service.train_model(ro, ClvTrainRequest())
        with pytest.raises(PermissionDeniedError):
            harness.clv_service.promote_model(ro, uuid4())
        with pytest.raises(PermissionDeniedError):
            harness.clv_service.predict_all(ro)
        assert harness.audit_repo.has_action(org.id, "permission.denied")

    def test_view_allowed_for_every_role(self, harness: Harness) -> None:
        org = harness.seed_org()
        for role in Role:
            ctx = harness.ctx_for(harness.seed_member(org, role=role))
            assert harness.clv_service.list_models(ctx) == []
            assert harness.clv_service.get_top_by_retention_value(ctx) == []
