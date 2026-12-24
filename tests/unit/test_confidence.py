"""Confidence label: how much of a multi-word question an entry answers."""

import pytest

from tools.search_journals.confidence import classify_confidence, compute_no_confident_match


@pytest.mark.parametrize(
    ("match_level", "share", "expected"),
    [
        ("literal", 1.0, "high"),
        ("all_terms", 1.0, "high"),
        ("partial", 0.5, "medium"),
        ("partial", 0.49, "low"),
    ],
)
def test_label_follows_the_share_of_words_found(match_level, share, expected) -> None:
    assert classify_confidence(match_level, share) == expected


class TestNoConfidentMatch:
    def test_empty_results(self) -> None:
        assert compute_no_confident_match([]) is True

    def test_all_low(self) -> None:
        results = [{"confidence": "low"}, {"confidence": "low"}]
        assert compute_no_confident_match(results) is True

    def test_has_medium(self) -> None:
        # Phase 4 T4.3: FTS=0 + top confidence=low → reject (tightened)
        results = [{"confidence": "low"}, {"confidence": "medium"}]
        assert compute_no_confident_match(results) is True

    def test_has_high(self) -> None:
        results = [{"confidence": "high"}]
        assert compute_no_confident_match(results) is False

    def test_mixed_with_none(self) -> None:
        results = [{"confidence": "none"}, {"confidence": "low"}]
        assert compute_no_confident_match(results) is True
