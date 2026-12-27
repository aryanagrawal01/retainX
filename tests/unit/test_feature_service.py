"""FeatureEngineeringService orchestration (with fakes)."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from retainx.core.exceptions import NotFoundError, PermissionDeniedError
from retainx.domain.enums import Role, TransactionType
from retainx.domain.read_models import CustomerUpsert, FeatureInputs, OrderRow
from retainx.features.feature_engineering.registry import FEATURE_SET_VERSION
from tests.harness import Harness


@pytest.fixture()
def harness() -> Harness:
    return Harness()


@pytest.fixture()
def analyst_ctx(harness: Harness):  # noqa: ANN202
    org = harness.seed_org()
    return harness.ctx_for(harness.seed_member(org, role=Role.ANALYST))


def _seed_customer(harness: Harness, org_id) -> object:  # noqa: ANN001
    harness.customers.upsert_batch(
        org_id, [CustomerUpsert(external_customer_id="C1", name="Acme", mrr=Decimal("100"))]
    )
    return harness.customers.get_by_external_id(org_id, "C1")


class TestCompute:
    def test_computes_and_stores_one_snapshot_per_customer(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        customer = _seed_customer(harness, analyst_ctx.org_id)
        harness.feature_source.inputs = [
            FeatureInputs(
                customer_id=customer.id,
                signup_date=None,
                contract_end_date=None,
                mrr=Decimal("100"),
                plan="pro",
                transactions=(
                    OrderRow(
                        harness.clock.now() - timedelta(days=5),
                        Decimal("200"),
                        TransactionType.PURCHASE,
                    ),
                ),
            )
        ]
        result = harness.feature_service.compute_features(analyst_ctx)

        assert result.customers_processed == 1
        assert result.feature_set_version == FEATURE_SET_VERSION
        assert len(harness.feature_snapshots.rows) == 1
        stored = harness.feature_snapshots.rows[0]
        assert stored.features["mrr"] == 100.0
        assert stored.features["plan_tier_encoded"] == 3.0
        assert stored.features["frequency_365d"] == 1.0
        assert harness.audit_repo.has_action(analyst_ctx.org_id, "features.computed")

    def test_load_inputs_called_with_cutoff(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        harness.feature_service.compute_features(analyst_ctx)
        assert harness.feature_source.calls
        _, as_of = harness.feature_source.calls[0]
        assert as_of == harness.clock.now()  # default cutoff is the clock's now

    def test_readonly_cannot_compute(self, harness: Harness) -> None:
        org = harness.seed_org()
        ro = harness.ctx_for(harness.seed_member(org, role=Role.READONLY))
        with pytest.raises(PermissionDeniedError):
            harness.feature_service.compute_features(ro)
        assert harness.audit_repo.has_action(org.id, "permission.denied")


class TestReads:
    def test_definitions_available_to_every_role(self, harness: Harness) -> None:
        org = harness.seed_org()
        for role in Role:
            ctx = harness.ctx_for(harness.seed_member(org, role=role))
            defs = harness.feature_service.list_definitions(ctx)
            assert len(defs) == 27

    def test_get_customer_features(self, harness: Harness, analyst_ctx) -> None:  # noqa: ANN001
        customer = _seed_customer(harness, analyst_ctx.org_id)
        harness.feature_source.inputs = [
            FeatureInputs(
                customer_id=customer.id,
                signup_date=None,
                contract_end_date=None,
                mrr=Decimal("55"),
                plan=None,
            )
        ]
        harness.feature_service.compute_features(analyst_ctx)
        dto = harness.feature_service.get_customer_features(analyst_ctx, customer.id)
        assert dto.customer_id == customer.id
        assert dto.features["mrr"] == 55.0

    def test_get_features_missing_customer(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        with pytest.raises(NotFoundError):
            harness.feature_service.get_customer_features(analyst_ctx, uuid4())

    def test_get_features_before_any_run(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        customer = _seed_customer(harness, analyst_ctx.org_id)
        with pytest.raises(NotFoundError):
            harness.feature_service.get_customer_features(analyst_ctx, customer.id)

    def test_latest_run_at(self, harness: Harness, analyst_ctx) -> None:  # noqa: ANN001
        assert harness.feature_service.latest_run_at(analyst_ctx) is None
        _seed_customer(harness, analyst_ctx.org_id)
        harness.feature_source.inputs = [
            FeatureInputs(
                customer_id=harness.customers.get_by_external_id(analyst_ctx.org_id, "C1").id,
                signup_date=None,
                contract_end_date=None,
                mrr=Decimal("1"),
                plan=None,
            )
        ]
        harness.feature_service.compute_features(analyst_ctx)
        assert harness.feature_service.latest_run_at(analyst_ctx) == harness.clock.now()
