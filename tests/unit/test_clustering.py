"""Behavioral clustering: determinism, k selection, profiles (FR-SEG-03)."""

from __future__ import annotations

from uuid import UUID

from retainx.features.segmentation import clustering


def _uid(n: int) -> UUID:
    return UUID(int=n)


def _two_group_population() -> list[tuple[UUID, dict[str, float]]]:
    # Group A: engaged (low recency, high frequency/usage).
    group_a = [
        (
            _uid(i),
            {
                "recency_days": 5.0,
                "frequency_365d": 12.0,
                "monetary_365d": 1200.0,
                "usage_events_30d": 40.0,
                "active_days_ratio_30d": 0.9,
                "tenure_months": 24.0,
                "tickets_90d": 0.0,
                "late_payment_count_365d": 0.0,
            },
        )
        for i in range(10)
    ]
    # Group B: disengaged (high recency, low frequency/usage, some tickets).
    group_b = [
        (
            _uid(100 + i),
            {
                "recency_days": 300.0,
                "frequency_365d": 1.0,
                "monetary_365d": 100.0,
                "usage_events_30d": 1.0,
                "active_days_ratio_30d": 0.05,
                "tenure_months": 3.0,
                "tickets_90d": 3.0,
                "late_payment_count_365d": 2.0,
            },
        )
        for i in range(10)
    ]
    return group_a + group_b


def test_separates_two_groups() -> None:
    result = clustering.cluster(_two_group_population())
    assert result.k == 2
    assert result.silhouette is not None
    assert result.silhouette > 0.5  # well-separated
    # The two seeded groups land in different clusters.
    labels = dict(result.assignments)
    assert labels[_uid(0)] != labels[_uid(100)]


def test_is_deterministic_under_fixed_seed() -> None:
    population = _two_group_population()
    first = clustering.cluster(population)
    second = clustering.cluster(population)
    assert first.k == second.k
    assert first.silhouette == second.silhouette
    assert dict(first.assignments) == dict(second.assignments)


def test_profiles_describe_clusters() -> None:
    result = clustering.cluster(_two_group_population())
    assert len(result.profiles) == result.k
    assert all(p.size > 0 for p in result.profiles)
    assert all(p.description for p in result.profiles)
    assert sum(p.size for p in result.profiles) == 20


def test_small_population_is_single_cluster() -> None:
    population = [(_uid(i), {"recency_days": float(i)}) for i in range(5)]
    result = clustering.cluster(population)
    assert result.k == 1
    assert result.silhouette is None
    assert all(index == 0 for _cid, index in result.assignments)


def test_no_variance_is_single_cluster() -> None:
    # 12 identical customers -> nothing to separate.
    population = [(_uid(i), {"recency_days": 10.0, "frequency_365d": 5.0}) for i in range(12)]
    result = clustering.cluster(population)
    assert result.k == 1


def test_empty_population() -> None:
    result = clustering.cluster([])
    assert result.k == 0
    assert result.assignments == []


def test_k_is_bounded_by_kmax() -> None:
    # The k range is bounded by K_MAX regardless of population size.
    population = [
        (_uid(i), {"recency_days": float(i * 37 % 400), "frequency_365d": float(i % 12)})
        for i in range(200)
    ]
    result = clustering.cluster(population)
    assert 1 <= result.k <= clustering.K_MAX
