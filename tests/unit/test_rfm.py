"""RFM segmentation: scores and the named-segment grid (FR-SEG-01)."""

from __future__ import annotations

import pytest

from retainx.domain.enums import RfmSegment
from retainx.features.segmentation import rfm


class TestScores:
    @pytest.mark.parametrize(
        ("days", "expected"),
        [(0, 5), (30, 5), (31, 4), (90, 4), (180, 3), (365, 2), (400, 1)],
    )
    def test_recency(self, days: float, expected: int) -> None:
        assert rfm.recency_score(days) == expected

    @pytest.mark.parametrize(
        ("freq", "expected"),
        [(12, 5), (11, 4), (6, 4), (3, 3), (1, 2), (0, 1)],
    )
    def test_frequency(self, freq: float, expected: int) -> None:
        assert rfm.frequency_score(freq) == expected

    def test_monetary_ratio(self) -> None:
        # mrr 100 -> annual expected 1200. monetary 1200 -> ratio 1.0 -> 5.
        assert rfm.monetary_score(1200, 100) == 5
        assert rfm.monetary_score(600, 100) == 3  # ratio 0.5
        assert rfm.monetary_score(0, 100) == 1

    def test_monetary_absolute_fallback(self) -> None:
        # No MRR -> absolute tiers.
        assert rfm.monetary_score(5000, 0) == 5
        assert rfm.monetary_score(250, 0) == 3
        assert rfm.monetary_score(0, 0) == 1


class TestGrid:
    @pytest.mark.parametrize(
        ("r", "f", "expected"),
        [
            (5, 5, RfmSegment.CHAMPIONS),
            (4, 4, RfmSegment.CHAMPIONS),
            (3, 3, RfmSegment.LOYAL),
            (5, 3, RfmSegment.LOYAL),
            (5, 1, RfmSegment.NEW_CUSTOMER),
            (4, 1, RfmSegment.PROMISING),
            (4, 2, RfmSegment.POTENTIAL_LOYALIST),
            (3, 1, RfmSegment.NEEDS_ATTENTION),
            (3, 2, RfmSegment.NEEDS_ATTENTION),
            (2, 4, RfmSegment.AT_RISK),
            (2, 3, RfmSegment.AT_RISK),
            (1, 3, RfmSegment.AT_RISK),
            (1, 5, RfmSegment.CANT_LOSE),
            (1, 4, RfmSegment.CANT_LOSE),
            (2, 2, RfmSegment.HIBERNATING),
            (2, 1, RfmSegment.HIBERNATING),
            (1, 1, RfmSegment.LOST),
            (1, 2, RfmSegment.LOST),
        ],
    )
    def test_segment_for(self, r: int, f: int, expected: RfmSegment) -> None:
        assert rfm.segment_for(r, f) is expected

    def test_grid_is_total(self) -> None:
        # Every (r, f) in 1..5 x 1..5 resolves to a segment (no gaps).
        for r in range(1, 6):
            for f in range(1, 6):
                assert isinstance(rfm.segment_for(r, f), RfmSegment)


def test_classify_champion() -> None:
    result = rfm.classify(
        {"recency_days": 5.0, "frequency_365d": 12.0, "monetary_365d": 1200.0, "mrr": 100.0}
    )
    assert result.segment is RfmSegment.CHAMPIONS
    assert result.recency_score == 5
    assert result.frequency_score == 5
    assert result.monetary_score == 5


def test_classify_lost() -> None:
    result = rfm.classify({"recency_days": 400.0, "frequency_365d": 0.0, "mrr": 100.0})
    assert result.segment is RfmSegment.LOST
