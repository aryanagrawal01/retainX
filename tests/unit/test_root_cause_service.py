"""RootCauseService: read-side root-cause explanations (FR-RCA)."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from retainx.core.exceptions import NotFoundError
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
def analyst_ctx(harness: Harness):  # noqa: ANN201
    org = harness.seed_org()
    return harness.ctx_for(harness.seed_member(org, role=Role.ANALYST))


def _seed_and_score(harness: Harness, org_id, total: int = 60):  # noqa: ANN001, ANN201
    """Train + promote a churn model, then score every customer. Returns the
    id of a customer engineered to be high-risk (heavy usage decline)."""
    target_id = None
    for i in range(total):
        ext = f"C{i}"
        positive = i % 3 == 0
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
        customer = harness.customers.get_by_external_id(org_id, ext)
        harness.feature_snapshots.add(
            FeatureSnapshot(
                id=uuid4(),
                org_id=org_id,
                customer_id=customer.id,
                feature_set_version="fs_v1",
                computed_at=_CUTOFF + timedelta(hours=i),
                features={
                    "recency_days": (300.0 if positive else 10.0) + i * 0.01,
                    "usage_events_30d": 1.0 if positive else 40.0,
                    "usage_slope_90d": -5.0 if positive else 0.5,
                    "days_since_last_login": 120.0 if positive else 1.0,
                    "frequency_365d": 1.0 if positive else 12.0,
                },
            )
        )
        if positive and target_id is None:
            target_id = customer.id

    admin = harness.ctx_for(harness.seed_member(harness.orgs.get(org_id), role=Role.ADMIN))
    model = harness.churn_service.train_model(admin, TrainRequest())
    harness.churn_service.promote_model(admin, model.id)
    harness.churn_scoring_service.score_all(admin)
    return target_id


class TestCustomerCauses:
    def test_no_customer_raises(self, harness: Harness, analyst_ctx) -> None:  # noqa: ANN001
        with pytest.raises(NotFoundError):
            harness.root_cause_service.get_customer_causes(analyst_ctx, uuid4())

    def test_customer_without_prediction_returns_none(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        harness.customers.upsert_batch(
            analyst_ctx.org_id,
            [CustomerUpsert(external_customer_id="NP", name="NP", mrr=Decimal("100"))],
        )
        customer = harness.customers.get_by_external_id(analyst_ctx.org_id, "NP")
        assert harness.root_cause_service.get_customer_causes(analyst_ctx, customer.id) is None

    def test_scored_customer_has_causes_and_drivers(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        target = _seed_and_score(harness, analyst_ctx.org_id)
        result = harness.root_cause_service.get_customer_causes(analyst_ctx, target)
        assert result is not None
        assert 0.0 <= result.confidence <= 1.0
        assert len(result.drivers) > 0
        # Every reason code on the record maps to a defined label.
        for cause in result.causes:
            assert cause.label
            assert cause.reason_code


class TestOrgDrivers:
    def test_empty_org_returns_no_drivers(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        assert harness.root_cause_service.get_org_drivers(analyst_ctx) == []

    def test_aggregates_across_scored_customers(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        _seed_and_score(harness, analyst_ctx.org_id)
        drivers = harness.root_cause_service.get_org_drivers(analyst_ctx)
        assert len(drivers) > 0
        # Sorted descending by customer_count.
        counts = [d.customer_count for d in drivers]
        assert counts == sorted(counts, reverse=True)
        for driver in drivers:
            assert 0.0 <= driver.share <= 1.0
