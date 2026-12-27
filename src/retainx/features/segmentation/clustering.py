"""Behavioral K-Means clustering (FR-SEG-03).

Clusters customers on a fixed subset of the fs_v1 features, selecting k by best
silhouette score across a small range, with a fixed random seed so runs are
reproducible. Each cluster gets a human-readable profile derived from its
standardized centroid (which features are notably high or low). Falls back to a
single cluster when there are too few customers or no variance to separate.

Uses a self-contained numpy implementation of Lloyd's algorithm with k-means++
initialization (see ADR-0007) rather than scikit-learn's KMeans; the result is
deterministic under the fixed seed and free of the native-threading issues that
make sklearn's KMeans unusable in the development environment.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

import numpy as np
import numpy.typing as npt

Features = Mapping[str, float | None]
FloatArray = npt.NDArray[np.float64]
IntArray = npt.NDArray[np.intp]

# Numeric features used for clustering; all are always present (counts/sums
# default to 0 in fs_v1), so no imputation is needed.
CLUSTER_FEATURES: tuple[str, ...] = (
    "recency_days",
    "frequency_365d",
    "monetary_365d",
    "usage_events_30d",
    "active_days_ratio_30d",
    "tenure_months",
    "tickets_90d",
    "late_payment_count_365d",
)

RANDOM_STATE = 42
N_INIT = 10
MAX_ITER = 100
K_MIN = 2
K_MAX = 6
MIN_SAMPLES_FOR_CLUSTERING = 10
# Silhouette is O(n^2); cap the sample it is computed on for large orgs.
MAX_SILHOUETTE_SAMPLES = 1500
_DESCRIPTION_FEATURES = 2  # how many distinguishing features to name
_HIGH_Z = 0.5  # |z| above which a centroid feature is "high"/"low"


@dataclass(frozen=True, slots=True)
class ClusterProfile:
    index: int
    name: str
    description: str
    size: int
    feature_means: dict[str, float]


@dataclass(frozen=True, slots=True)
class ClusteringResult:
    k: int
    silhouette: float | None
    assignments: list[tuple[UUID, int]]
    profiles: list[ClusterProfile]


# --- numpy K-Means ----------------------------------------------------------


def _kmeans_plus_plus(x: FloatArray, k: int, rng: np.random.RandomState) -> FloatArray:
    n = x.shape[0]
    centroids = np.empty((k, x.shape[1]), dtype=float)
    centroids[0] = x[rng.randint(n)]
    closest = ((x - centroids[0]) ** 2).sum(axis=1)
    for c in range(1, k):
        total = closest.sum()
        probs = closest / total if total > 0 else np.full(n, 1.0 / n)
        centroids[c] = x[rng.choice(n, p=probs)]
        closest = np.minimum(closest, ((x - centroids[c]) ** 2).sum(axis=1))
    return centroids


def _lloyd(x: FloatArray, k: int, seed: int) -> tuple[IntArray, FloatArray, float]:
    rng = np.random.RandomState(seed)
    centroids = _kmeans_plus_plus(x, k, rng)
    labels = np.zeros(x.shape[0], dtype=np.intp)
    for iteration in range(MAX_ITER):
        distances = ((x[:, None, :] - centroids[None, :, :]) ** 2).sum(axis=2)
        new_labels = distances.argmin(axis=1).astype(np.intp)
        if iteration > 0 and np.array_equal(new_labels, labels):
            break
        labels = new_labels
        for c in range(k):
            mask = labels == c
            if mask.any():
                centroids[c] = x[mask].mean(axis=0)
    inertia = float(((x - centroids[labels]) ** 2).sum())
    return labels, centroids, inertia


def _best_kmeans(x: FloatArray, k: int) -> tuple[IntArray, FloatArray]:
    best: tuple[IntArray, FloatArray, float] | None = None
    for i in range(N_INIT):
        labels, centroids, inertia = _lloyd(x, k, RANDOM_STATE + i)
        if best is None or inertia < best[2]:
            best = (labels, centroids, inertia)
    assert best is not None
    return best[0], best[1]


def _silhouette(x: FloatArray, labels: IntArray) -> float:
    n = len(labels)
    if n > MAX_SILHOUETTE_SAMPLES:
        rng = np.random.RandomState(RANDOM_STATE)
        idx = rng.choice(n, MAX_SILHOUETTE_SAMPLES, replace=False)
        x, labels = x[idx], labels[idx]
        n = len(labels)
    distances = np.sqrt(((x[:, None, :] - x[None, :, :]) ** 2).sum(axis=2))
    clusters = np.unique(labels)
    scores = np.zeros(n)
    for i in range(n):
        same = labels == labels[i]
        same[i] = False
        a = distances[i, same].mean() if same.any() else 0.0
        b = np.inf
        for c in clusters:
            if c == labels[i]:
                continue
            other = labels == c
            if other.any():
                b = min(b, float(distances[i, other].mean()))
        denom = max(a, b)
        scores[i] = (b - a) / denom if denom > 0 else 0.0
    return float(scores.mean())


# --- Feature matrix / profiling ---------------------------------------------


def _matrix(customers: Sequence[tuple[UUID, Features]]) -> FloatArray:
    return np.array(
        [[float(feat.get(name) or 0.0) for name in CLUSTER_FEATURES] for _cid, feat in customers],
        dtype=float,
    )


def _standardize(raw: FloatArray) -> FloatArray:
    std = raw.std(axis=0)
    std_safe = np.where(std > 0, std, 1.0)
    scaled: FloatArray = (raw - raw.mean(axis=0)) / std_safe
    return scaled


def _label(feature: str) -> str:
    return feature.replace("_", " ")


def _describe(scaled_centroid: FloatArray) -> str:
    """Name the two features whose standardized centroid deviates most."""
    order = np.argsort(-np.abs(scaled_centroid))
    parts: list[str] = []
    for idx in order[:_DESCRIPTION_FEATURES]:
        z = scaled_centroid[idx]
        if abs(z) < _HIGH_Z:
            continue
        parts.append(f"{'high' if z > 0 else 'low'} {_label(CLUSTER_FEATURES[idx])}")
    return ", ".join(parts).capitalize() if parts else "Typical customers"


def cluster(customers: Sequence[tuple[UUID, Features]]) -> ClusteringResult:
    if len(customers) < MIN_SAMPLES_FOR_CLUSTERING:
        return _single_cluster(customers)

    raw = _matrix(customers)
    if not np.any(raw.std(axis=0) > 0):
        return _single_cluster(customers)
    scaled = _standardize(raw)

    best: tuple[int, float, IntArray, FloatArray] | None = None
    max_k = min(K_MAX, len(customers) - 1)
    for k in range(K_MIN, max_k + 1):
        labels, centroids = _best_kmeans(scaled, k)
        if np.unique(labels).size < K_MIN:  # silhouette needs >= 2 clusters
            continue
        score = _silhouette(scaled, labels)
        if best is None or score > best[1]:
            best = (k, score, labels, centroids)

    if best is None:
        return _single_cluster(customers)

    k, silhouette, labels, centroids = best
    return ClusteringResult(
        k=k,
        silhouette=round(silhouette, 4),
        assignments=[(cid, int(labels[i])) for i, (cid, _feat) in enumerate(customers)],
        profiles=_profiles(raw, labels, centroids, k),
    )


def _profiles(
    raw: FloatArray, labels: IntArray, scaled_centroids: FloatArray, k: int
) -> list[ClusterProfile]:
    profiles: list[ClusterProfile] = []
    for index in range(k):
        mask = labels == index
        means = raw[mask].mean(axis=0)
        profiles.append(
            ClusterProfile(
                index=index,
                name=f"Cluster {index + 1}",
                description=_describe(scaled_centroids[index]),
                size=int(mask.sum()),
                feature_means={
                    name: round(float(means[j]), 2) for j, name in enumerate(CLUSTER_FEATURES)
                },
            )
        )
    return profiles


def _single_cluster(customers: Sequence[tuple[UUID, Features]]) -> ClusteringResult:
    if not customers:
        return ClusteringResult(k=0, silhouette=None, assignments=[], profiles=[])
    raw = _matrix(customers)
    means = raw.mean(axis=0)
    profile = ClusterProfile(
        index=0,
        name="Cluster 1",
        description="All customers",
        size=len(customers),
        feature_means={name: round(float(means[j]), 2) for j, name in enumerate(CLUSTER_FEATURES)},
    )
    return ClusteringResult(
        k=1,
        silhouette=None,
        assignments=[(cid, 0) for cid, _feat in customers],
        profiles=[profile],
    )
