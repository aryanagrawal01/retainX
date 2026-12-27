"""RFM segmentation (FR-SEG-01).

Scores recency, frequency, and monetary value each on a 1-5 scale from the
fs_v1 features (fixed, documented thresholds — deterministic per customer), then
maps the (R, F) grid to a named segment. The mapping is total: every one of the
25 (R, F) combinations resolves to exactly one segment.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from retainx.domain.enums import RfmSegment

Features = Mapping[str, float | None]


@dataclass(frozen=True, slots=True)
class RfmResult:
    segment: RfmSegment
    recency_score: int
    frequency_score: int
    monetary_score: int


def _f(features: Features, name: str) -> float:
    value = features.get(name)
    return float(value) if value is not None else 0.0


def recency_score(recency_days: float) -> int:
    if recency_days <= 30:
        return 5
    if recency_days <= 90:
        return 4
    if recency_days <= 180:
        return 3
    if recency_days <= 365:
        return 2
    return 1


def frequency_score(frequency_365d: float) -> int:
    if frequency_365d >= 12:
        return 5
    if frequency_365d >= 6:
        return 4
    if frequency_365d >= 3:
        return 3
    if frequency_365d >= 1:
        return 2
    return 1


def monetary_score(monetary_365d: float, mrr: float) -> int:  # noqa: PLR0911
    """Revenue relative to annual expected (mrr x 12); absolute fallback when
    there is no recurring revenue to normalize against (5-level scale, 2 paths)."""
    if mrr > 0:
        ratio = monetary_365d / (mrr * 12.0)
        if ratio >= 1.0:
            return 5
        if ratio >= 0.75:
            return 4
        if ratio >= 0.5:
            return 3
        if ratio >= 0.25:
            return 2
        return 1
    if monetary_365d >= 5000:
        return 5
    if monetary_365d >= 1000:
        return 4
    if monetary_365d >= 250:
        return 3
    if monetary_365d >= 1:
        return 2
    return 1


def segment_for(r: int, f: int) -> RfmSegment:  # noqa: PLR0911  # one branch per RFM cell group
    if r >= 4 and f >= 4:
        return RfmSegment.CHAMPIONS
    if r >= 3 and f >= 3:
        return RfmSegment.LOYAL
    if r == 5 and f == 1:
        return RfmSegment.NEW_CUSTOMER
    if r >= 4 and f == 1:
        return RfmSegment.PROMISING
    if r >= 4 and f == 2:
        return RfmSegment.POTENTIAL_LOYALIST
    if r == 3:
        return RfmSegment.NEEDS_ATTENTION
    if r <= 2 and f >= 4:
        return RfmSegment.CANT_LOSE if r == 1 else RfmSegment.AT_RISK
    if r <= 2 and f == 3:
        return RfmSegment.AT_RISK
    if r == 2:
        return RfmSegment.HIBERNATING
    return RfmSegment.LOST


def classify(features: Features) -> RfmResult:
    r = recency_score(_f(features, "recency_days"))
    f = frequency_score(_f(features, "frequency_365d"))
    m = monetary_score(_f(features, "monetary_365d"), _f(features, "mrr"))
    return RfmResult(
        segment=segment_for(r, f), recency_score=r, frequency_score=f, monetary_score=m
    )
