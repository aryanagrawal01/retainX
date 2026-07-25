"""RevenueRiskService: MRR/ARR at risk, breakdowns, trend, at-risk queue (FR-RAR)."""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

import pytest

from retainx.core.exceptions import PermissionDeniedError
from retainx.domain.entities import ChurnPrediction, Segment, SegmentMembership
from retainx.domain.enums import RiskBand, Role, SegmentScheme
from retainx.domain.read_models import CustomerUpsert
from tests.factories import FIXED_NOW
from tests.harness import Harness


@pytest.fixture()
def harness() -> Harness:
    return Harness()


@pytest.fixture()
def analyst_ctx(harness: Harness):  # noqa: ANN201
    org = harness.seed_org()
    return harness.ctx_for(harness.seed_member(org, role=Role.ANALYST))


def _seed_customer_with_prediction(
    harness: Harness,
    org_id,  # noqa: ANN001
    ext: str,
    *,
    mrr: str,
    probability: str,
    band: RiskBand,
    region: str | None = None,
    product: str | None = None,
):
    harness.customers.upsert_batch(
        org_id,
        [
            CustomerUpsert(
                external_customer_id=ext,
                name=ext,
                mrr=Decimal(mrr),
                region=region,
                product=product,
            )
        ],
    )
    customer = harness.customers.get_by_external_id(org_id, ext)
    assert customer is not None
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
            risk_band=band,
            prediction_metadata={},
        )
    )
    return customer.id


class TestComputeAndRead:
    def test_compute_snapshot_sums_mrr_times_probability(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        _seed_customer_with_prediction(
            harness,
            analyst_ctx.org_id,
            "A",
            mrr="1000",
            probability="0.20",
            band=RiskBand.MEDIUM,
            region="US",
            product="Core",
        )
        _seed_customer_with_prediction(
            harness,
            analyst_ctx.org_id,
            "B",
            mrr="500",
            probability="0.80",
            band=RiskBand.CRITICAL,
            region="EU",
            product="Core",
        )
        snapshot = harness.revenue_risk_service.compute_snapshot(analyst_ctx)

        expected_mrr_at_risk = 1000 * 0.20 + 500 * 0.80  # 200 + 400 = 600
        assert snapshot.mrr_at_risk == pytest.approx(expected_mrr_at_risk, abs=0.01)
        assert snapshot.arr_at_risk == pytest.approx(expected_mrr_at_risk * 12, abs=0.01)
        assert snapshot.breakdown["region"]["US"] == pytest.approx(200.0, abs=0.01)
        assert snapshot.breakdown["region"]["EU"] == pytest.approx(400.0, abs=0.01)
        assert snapshot.breakdown["band"]["critical"] == pytest.approx(400.0, abs=0.01)
        assert harness.audit_repo.has_action(analyst_ctx.org_id, "revenue_risk.computed")

    def test_empty_org_computes_zero(self, harness: Harness, analyst_ctx) -> None:  # noqa: ANN001
        snapshot = harness.revenue_risk_service.compute_snapshot(analyst_ctx)
        assert snapshot.mrr_at_risk == 0.0
        assert snapshot.arr_at_risk == 0.0

    def test_get_latest_returns_most_recent(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        _seed_customer_with_prediction(
            harness, analyst_ctx.org_id, "A", mrr="100", probability="0.5", band=RiskBand.HIGH
        )
        harness.revenue_risk_service.compute_snapshot(analyst_ctx)
        latest = harness.revenue_risk_service.get_latest(analyst_ctx)
        assert latest is not None
        assert latest.mrr_at_risk == pytest.approx(50.0, abs=0.01)

    def test_get_latest_none_when_never_computed(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        assert harness.revenue_risk_service.get_latest(analyst_ctx) is None

    def test_get_trend_returns_snapshots_in_window(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        harness.revenue_risk_service.compute_snapshot(analyst_ctx)
        harness.revenue_risk_service.compute_snapshot(analyst_ctx)
        trend = harness.revenue_risk_service.get_trend(analyst_ctx, window_days=90)
        assert len(trend) == 2

    def test_get_breakdown_reads_from_latest_snapshot(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        _seed_customer_with_prediction(
            harness,
            analyst_ctx.org_id,
            "A",
            mrr="200",
            probability="0.5",
            band=RiskBand.HIGH,
            product="Widgets",
        )
        harness.revenue_risk_service.compute_snapshot(analyst_ctx)
        breakdown = harness.revenue_risk_service.get_breakdown(analyst_ctx, "product")
        assert breakdown["Widgets"] == pytest.approx(100.0, abs=0.01)

    def test_get_breakdown_empty_when_no_snapshot(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        assert harness.revenue_risk_service.get_breakdown(analyst_ctx, "region") == {}


class TestSegmentBreakdown:
    def test_breaks_down_by_rfm_segment(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        customer_id = _seed_customer_with_prediction(
            harness, analyst_ctx.org_id, "A", mrr="300", probability="0.5", band=RiskBand.HIGH
        )
        segment = Segment(
            id=uuid4(),
            org_id=analyst_ctx.org_id,
            scheme=SegmentScheme.RFM,
            name="Champions",
            description=None,
            profile={},
        )
        harness.segments.rows[segment.id] = segment
        harness.segment_memberships.add(
            SegmentMembership(
                id=uuid4(),
                org_id=analyst_ctx.org_id,
                customer_id=customer_id,
                segment_id=segment.id,
                assigned_at=FIXED_NOW,
            )
        )
        snapshot = harness.revenue_risk_service.compute_snapshot(analyst_ctx)
        assert snapshot.breakdown["segment"]["Champions"] == pytest.approx(150.0, abs=0.01)


class TestAtRiskQueue:
    def test_queue_sorted_by_dollars_descending(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        _seed_customer_with_prediction(
            harness,
            analyst_ctx.org_id,
            "SMALL",
            mrr="100",
            probability="0.9",
            band=RiskBand.CRITICAL,
        )
        _seed_customer_with_prediction(
            harness, analyst_ctx.org_id, "BIG", mrr="5000", probability="0.1", band=RiskBand.LOW
        )
        queue = harness.revenue_risk_service.get_at_risk_queue(analyst_ctx)
        assert [row.external_customer_id for row in queue] == ["BIG", "SMALL"]
        assert queue[0].mrr_at_risk == pytest.approx(500.0, abs=0.01)


class TestCriticalRiskNotification:
    """FR-NOT-01: computing a snapshot with critical-risk customers notifies
    every Admin/Executive in the org."""

    def test_notifies_admins_and_executives_when_critical_customers_exist(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        org = harness.orgs.get(analyst_ctx.org_id)
        admin = harness.seed_member(org, role=Role.ADMIN)
        executive = harness.seed_member(org, role=Role.EXECUTIVE)
        campaign_manager = harness.seed_member(org, role=Role.CAMPAIGN_MANAGER)
        _seed_customer_with_prediction(
            harness, analyst_ctx.org_id, "C1", mrr="100", probability="0.9", band=RiskBand.CRITICAL
        )

        harness.revenue_risk_service.compute_snapshot(analyst_ctx)

        admin_ctx = harness.ctx_for(admin)
        exec_ctx = harness.ctx_for(executive)
        cm_ctx = harness.ctx_for(campaign_manager)
        assert harness.notification_service.unread_count(admin_ctx) == 1
        assert harness.notification_service.unread_count(exec_ctx) == 1
        assert harness.notification_service.unread_count(cm_ctx) == 0

    def test_no_notification_without_critical_customers(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        org = harness.orgs.get(analyst_ctx.org_id)
        admin = harness.seed_member(org, role=Role.ADMIN)
        _seed_customer_with_prediction(
            harness, analyst_ctx.org_id, "C1", mrr="100", probability="0.1", band=RiskBand.LOW
        )

        harness.revenue_risk_service.compute_snapshot(analyst_ctx)

        admin_ctx = harness.ctx_for(admin)
        assert harness.notification_service.unread_count(admin_ctx) == 0


class TestGuards:
    def test_readonly_cannot_compute(self, harness: Harness) -> None:
        org = harness.seed_org()
        ro = harness.ctx_for(harness.seed_member(org, role=Role.READONLY))
        with pytest.raises(PermissionDeniedError):
            harness.revenue_risk_service.compute_snapshot(ro)
        assert harness.audit_repo.has_action(org.id, "permission.denied")

    def test_view_allowed_for_every_role(self, harness: Harness) -> None:
        org = harness.seed_org()
        for role in Role:
            ctx = harness.ctx_for(harness.seed_member(org, role=role))
            assert harness.revenue_risk_service.get_latest(ctx) is None
            assert harness.revenue_risk_service.get_at_risk_queue(ctx) == []
