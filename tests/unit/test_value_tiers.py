"""Value-tier segmentation: metric and quartile assignment (FR-SEG-02)."""

from __future__ import annotations

from uuid import UUID

from retainx.domain.enums import ValueTier
from retainx.features.segmentation import value


def _uid(n: int) -> UUID:
    return UUID(int=n)


class TestMetric:
    def test_uses_annualized_mrr(self) -> None:
        assert value.value_metric({"mrr": 100.0, "monetary_365d": 50.0}) == 1200.0

    def test_falls_back_to_revenue_without_mrr(self) -> None:
        assert value.value_metric({"mrr": 0.0, "monetary_365d": 500.0}) == 500.0


class TestTiers:
    def test_four_customers_one_per_tier(self) -> None:
        customers = [
            (_uid(1), {"mrr": 400.0}),  # highest
            (_uid(2), {"mrr": 300.0}),
            (_uid(3), {"mrr": 200.0}),
            (_uid(4), {"mrr": 100.0}),  # lowest
        ]
        result = {a.customer_id: a.tier for a in value.assign_tiers(customers)}
        assert result[_uid(1)] is ValueTier.PLATINUM
        assert result[_uid(2)] is ValueTier.GOLD
        assert result[_uid(3)] is ValueTier.SILVER
        assert result[_uid(4)] is ValueTier.BRONZE

    def test_balanced_quartiles_for_eight(self) -> None:
        customers = [(_uid(i), {"mrr": float(100 - i)}) for i in range(8)]
        counts: dict[ValueTier, int] = {}
        for a in value.assign_tiers(customers):
            counts[a.tier] = counts.get(a.tier, 0) + 1
        # Rank-based split -> exactly two per tier.
        assert all(count == 2 for count in counts.values())
        assert set(counts) == set(ValueTier)

    def test_stable_tie_break(self) -> None:
        # Equal value: order determined by customer id, deterministic.
        customers = [(_uid(2), {"mrr": 100.0}), (_uid(1), {"mrr": 100.0})]
        first = value.assign_tiers(customers)
        second = value.assign_tiers(list(reversed(customers)))
        assert {a.customer_id: a.tier for a in first} == {a.customer_id: a.tier for a in second}

    def test_empty(self) -> None:
        assert value.assign_tiers([]) == []
