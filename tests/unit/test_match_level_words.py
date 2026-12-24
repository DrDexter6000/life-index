#!/usr/bin/env python3
"""How many of the words asked for a text contains (behind ``match_level``)."""

from __future__ import annotations


class TestCountDistinctTokenHits:
    def test_all_tokens_present(self) -> None:
        from tools.search_journals.keyword_pipeline import _count_distinct_token_hits

        hits = _count_distinct_token_hits("量子计算机编程语言", ["量子", "计算", "编程"])

        assert hits == 3

    def test_partial_match(self) -> None:
        from tools.search_journals.keyword_pipeline import _count_distinct_token_hits

        hits = _count_distinct_token_hits("量子力学基本原理", ["量子", "计算", "编程"])

        assert hits == 1

    def test_no_match(self) -> None:
        from tools.search_journals.keyword_pipeline import _count_distinct_token_hits

        hits = _count_distinct_token_hits("红烧肉做法", ["量子", "计算"])

        assert hits == 0

    def test_case_insensitive_and_distinct(self) -> None:
        from tools.search_journals.keyword_pipeline import _count_distinct_token_hits

        hits = _count_distinct_token_hits(
            "Google Stitch google integration", ["google", "stitch", "google"]
        )

        assert hits == 2
