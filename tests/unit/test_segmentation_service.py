"""SegmentationService orchestration: runs, membership replacement, RBAC (FR-SEG)."""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from retainx.core.exceptions import NotFoundError, PermissionDeniedError
from retainx.domain.entities import FeatureSnapshot
from retainx.domain.enums import Role, SegmentScheme
from retainx.domain.read_models import CustomerUpsert
from tests.harness import Harness


@pytest.fixture()
def harness() -> Harness:
    return Harness()


@pytest.fixture()
def analyst_ctx(harness: Harness):  # noqa: ANN202
    org = harness.seed_org()
    return harness.ctx_for(harness.seed_member(org, role=Role.ANALYST))


def _seed(harness: Harness, org_id: UUID, ext: str, features: dict) -> UUID:  # noqa: ANN001
    harness.customers.upsert_batch(
        org_id, [CustomerUpsert(external_customer_id=ext, name=ext, mrr=Decimal("100"))]
    )
    cid = harness.customers.get_by_external_id(org_id, ext).id  # type: ignore[union-attr]
    harness.feature_snapshots.add(
        FeatureSnapshot(
            id=uuid4(),
            org_id=org_id,
            customer_id=cid,
            feature_set_version="fs_v1",
            computed_at=harness.clock.now(),
            features=features,
        )
    )
    return cid


class TestRfmRun:
    def test_assigns_and_stores_membership(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        cid = _seed(
            harness,
            analyst_ctx.org_id,
            "C1",
            {"recency_days": 5.0, "frequency_365d": 12.0, "monetary_365d": 1200.0, "mrr": 100.0},
        )
        result = harness.segmentation_service.run_rfm(analyst_ctx)
        assert result.scheme is SegmentScheme.RFM
        assert result.customers_assigned == 1
        assert harness.audit_repo.has_action(analyst_ctx.org_id, "segments.computed")

        segments = harness.segmentation_service.get_customer_segments(analyst_ctx, cid)
        assert len(segments.segments) == 1
        assert segments.segments[0].name == "Champions"

    def test_rerun_replaces_membership(self, harness: Harness, analyst_ctx) -> None:  # noqa: ANN001
        cid = _seed(
            harness,
            analyst_ctx.org_id,
            "C1",
            {"recency_days": 5.0, "frequency_365d": 12.0, "monetary_365d": 1200.0, "mrr": 100.0},
        )
        harness.segmentation_service.run_rfm(analyst_ctx)
        # Change the customer's features to a lapsed profile and rerun.
        harness.feature_snapshots.rows.clear()
        harness.feature_snapshots.add(
            FeatureSnapshot(
                id=uuid4(),
                org_id=analyst_ctx.org_id,
                customer_id=cid,
                feature_set_version="fs_v1",
                computed_at=harness.clock.now(),
                features={"recency_days": 400.0, "frequency_365d": 0.0, "mrr": 100.0},
            )
        )
        harness.segmentation_service.run_rfm(analyst_ctx)

        segments = harness.segmentation_service.get_customer_segments(analyst_ctx, cid)
        # Still exactly one RFM membership (replaced, not duplicated).
        rfm_memberships = [s for s in segments.segments if s.scheme is SegmentScheme.RFM]
        assert len(rfm_memberships) == 1
        assert rfm_memberships[0].name == "Lost"


class TestValueRun:
    def test_quartile_tiers(self, harness: Harness, analyst_ctx) -> None:  # noqa: ANN001
        harness.customers.upsert_batch(
            analyst_ctx.org_id,
            [
                CustomerUpsert(external_customer_id="hi", name="hi", mrr=Decimal("400")),
                CustomerUpsert(external_customer_id="lo", name="lo", mrr=Decimal("100")),
            ],
        )
        for ext in ("hi", "lo"):
            c = harness.customers.get_by_external_id(analyst_ctx.org_id, ext)
            harness.feature_snapshots.add(
                FeatureSnapshot(
                    id=uuid4(),
                    org_id=analyst_ctx.org_id,
                    customer_id=c.id,  # type: ignore[union-attr]
                    feature_set_version="fs_v1",
                    computed_at=harness.clock.now(),
                    features={"mrr": float(c.mrr)},  # type: ignore[union-attr]
                )
            )
        result = harness.segmentation_service.run_value_tiers(analyst_ctx)
        assert result.customers_assigned == 2

        stats = harness.segmentation_service.get_scheme_stats(analyst_ctx, SegmentScheme.VALUE)
        assert stats.total_customers == 2


class TestReadsAndGuards:
    def test_one_membership_per_scheme(self, harness: Harness, analyst_ctx) -> None:  # noqa: ANN001
        cid = _seed(harness, analyst_ctx.org_id, "C1", {"recency_days": 5.0, "mrr": 100.0})
        harness.segmentation_service.run_rfm(analyst_ctx)
        harness.segmentation_service.run_value_tiers(analyst_ctx)
        segments = harness.segmentation_service.get_customer_segments(analyst_ctx, cid)
        schemes = [s.scheme for s in segments.segments]
        # One per scheme, no duplicates.
        assert len(schemes) == len(set(schemes))
        assert SegmentScheme.RFM in schemes
        assert SegmentScheme.VALUE in schemes

    def test_readonly_cannot_run(self, harness: Harness) -> None:
        org = harness.seed_org()
        ro = harness.ctx_for(harness.seed_member(org, role=Role.READONLY))
        with pytest.raises(PermissionDeniedError):
            harness.segmentation_service.run_rfm(ro)
        assert harness.audit_repo.has_action(org.id, "permission.denied")

    def test_view_allowed_for_every_role(self, harness: Harness) -> None:
        org = harness.seed_org()
        for role in Role:
            ctx = harness.ctx_for(harness.seed_member(org, role=role))
            harness.segmentation_service.get_scheme_stats(ctx, SegmentScheme.RFM)

    def test_customer_segments_missing_customer(
        self, harness: Harness, analyst_ctx
    ) -> None:  # noqa: ANN001
        with pytest.raises(NotFoundError):
            harness.segmentation_service.get_customer_segments(analyst_ctx, uuid4())

    def test_empty_org_runs_cleanly(self, harness: Harness, analyst_ctx) -> None:  # noqa: ANN001
        result = harness.segmentation_service.run_clustering(analyst_ctx)
        assert result.customers_assigned == 0
