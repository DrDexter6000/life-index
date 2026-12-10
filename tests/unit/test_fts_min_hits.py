#!/usr/bin/env python3
"""Tests for FTS OR-query min-hits filtering (Round 10 T3.1)."""

from __future__ import annotations

from unittest.mock import patch


class TestComputeMinRequiredHits:
    def test_multi_token_query_requires_40_percent_rounded_up(self) -> None:
        from tools.search_journals.keyword_pipeline import _compute_min_required_hits

        required, non_stop = _compute_min_required_hits(["量子", "计算", "机", "编程", "语言"])

        assert required == 2
        assert non_stop == ["量子", "计算", "机", "编程", "语言"]

    def test_two_token_query_still_requires_two_hits(self) -> None:
        from tools.search_journals.keyword_pipeline import _compute_min_required_hits

        required, non_stop = _compute_min_required_hits(["睡眠", "不足"])

        assert required == 2
        assert non_stop == ["睡眠", "不足"]

    def test_single_token_query_skips_filter(self) -> None:
        from tools.search_journals.keyword_pipeline import _compute_min_required_hits

        required, non_stop = _compute_min_required_hits(["晴岚"])

        assert required == 0
        assert non_stop == ["晴岚"]

    def test_single_non_stopword_after_stopword_filter_skips(self) -> None:
        from tools.search_journals.keyword_pipeline import _compute_min_required_hits

        required, non_stop = _compute_min_required_hits(["今天", "最近", "有点", "累"])

        assert required == 0
        assert non_stop == ["累"]

    def test_all_stopwords_skip_filter(self) -> None:
        from tools.search_journals.keyword_pipeline import _compute_min_required_hits

        required, non_stop = _compute_min_required_hits(["的", "了", "在"])

        assert required == 0
        assert non_stop == []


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


class TestPipelineFTSMinHits:
    def test_segmented_fts_results_are_post_filtered_by_distinct_hits(self) -> None:
        from tools.search_journals.keyword_pipeline import run_keyword_pipeline

        with patch("tools.search_journals.keyword_pipeline.search_l2_metadata") as mock_l2:
            with patch(
                "tools.search_journals.keyword_pipeline._segment_query_for_fts",
                return_value=("量子 计算 编程 语言 未来", True),
            ):
                with patch("tools.lib.search_index.search_fts") as mock_fts:
                    with patch(
                        "tools.search_journals.keyword_pipeline.search_l3_content"
                    ) as mock_l3:
                        mock_l2.return_value = {
                            "results": [],
                            "truncated": False,
                            "total_available": 0,
                        }
                        mock_fts.return_value = [
                            {
                                "path": "Journals/2026/04/weak.md",
                                "title": "量子随想",
                                "date": "2026-04-01",
                                "snippet": "只提到量子",
                                "relevance": 80,
                            },
                            {
                                "path": "Journals/2026/04/strong.md",
                                "title": "量子计算学习",
                                "date": "2026-04-02",
                                "snippet": "最近在研究编程语言",
                                "relevance": 78,
                            },
                        ]
                        mock_l3.return_value = []

                        _, _, l3_results, _, _, _ = run_keyword_pipeline(
                            query="量子计算编程语言未来", use_index=True
                        )

        assert mock_fts.call_count == 1
        assert mock_fts.call_args.args[0] == "量子 OR 计算 OR 编程 OR 语言 OR 未来"
        assert [item["title"] for item in l3_results] == ["量子计算学习"]

    def test_segmented_query_with_single_non_stopword_skips_filter(self) -> None:
        from tools.search_journals.keyword_pipeline import run_keyword_pipeline

        with patch("tools.search_journals.keyword_pipeline.search_l2_metadata") as mock_l2:
            with patch(
                "tools.search_journals.keyword_pipeline._segment_query_for_fts",
                return_value=("今天 最近 有点 累", True),
            ):
                with patch("tools.lib.search_index.search_fts") as mock_fts:
                    with patch(
                        "tools.search_journals.keyword_pipeline.search_l3_content"
                    ) as mock_l3:
                        mock_l2.return_value = {
                            "results": [],
                            "truncated": False,
                            "total_available": 0,
                        }
                        mock_fts.return_value = [
                            {
                                "path": "Journals/2026/04/tired.md",
                                "title": "今天有点困",
                                "date": "2026-04-03",
                                "snippet": "最近真累",
                                "relevance": 75,
                            },
                            {
                                "path": "Journals/2026/04/other.md",
                                "title": "普通记录",
                                "date": "2026-04-04",
                                "snippet": "没有相关词",
                                "relevance": 72,
                            },
                        ]
                        mock_l3.return_value = []

                        _, _, l3_results, _, _, _ = run_keyword_pipeline(
                            query="今天最近有点累", use_index=True
                        )

        assert [item["title"] for item in l3_results] == ["今天有点困", "普通记录"]


class TestLiteralMatchSurvivesMinHits:
    """An entry that literally contains the whole query is never excluded."""

    def _run(self, mock_fts_results: list[dict]) -> list[dict]:
        from tools.search_journals.keyword_pipeline import run_keyword_pipeline

        with patch("tools.search_journals.keyword_pipeline.search_l2_metadata") as mock_l2:
            with patch(
                "tools.search_journals.keyword_pipeline._segment_query_for_fts",
                return_value=("桥上 拍", True),
            ):
                with patch("tools.lib.search_index.search_fts") as mock_fts:
                    with patch(
                        "tools.search_journals.keyword_pipeline.search_l3_content"
                    ) as mock_l3:
                        mock_l2.return_value = {
                            "results": [],
                            "truncated": False,
                            "total_available": 0,
                        }
                        mock_fts.return_value = mock_fts_results
                        mock_l3.return_value = []

                        _, _, l3_results, _, _, _ = run_keyword_pipeline(
                            query="桥上拍的", use_index=True
                        )
        return l3_results

    def test_cjk_entry_whose_indexed_text_contains_the_raw_query_is_kept(self) -> None:
        results = self._run(
            [
                {
                    "path": "Journals/2026/03/life-index_2026-03-09_001.md",
                    "title": "风景",
                    "date": "2026-03-09",
                    "snippet": "这 是 桥 上 <mark>拍</mark> 的 照片 水 很 清",
                    "relevance": 70,
                }
            ]
        )

        assert [item["title"] for item in results] == ["风景"]

    def test_low_hit_entry_without_the_whole_query_is_still_dropped(self) -> None:
        results = self._run(
            [
                {
                    "path": "Journals/2026/03/life-index_2026-03-10_001.md",
                    "title": "随想",
                    "date": "2026-03-10",
                    "snippet": "只 提 到 桥 上 而已",
                    "relevance": 60,
                }
            ]
        )

        assert results == []


class TestChineseLiteralMatchThroughSearch:
    def test_the_whole_query_is_not_dropped_by_the_min_hits_threshold(
        self, tmp_path, monkeypatch
    ) -> None:
        """CLI entry point: 桥上 finds the entry, and so does 桥上拍的."""
        from tools.search_journals.__main__ import run_search

        fragment = tmp_path / "Journals" / "2026" / "03" / "life-index_2026-03-09_001.md"
        fragment.parent.mkdir(parents=True)
        fragment.write_text(
            '---\ntitle: "风景"\ndate: 2026-03-09\ntopic: [life]\n---\n'
            "\n这是桥上拍的照片，水很清。\n",
            encoding="utf-8",
        )
        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))

        short = run_search(query="桥上", limit=0, include_events=False)
        whole = run_search(query="桥上拍的", limit=0, include_events=False)

        assert short["success"] is True
        assert short["total_matches"] == 1
        assert whole["success"] is True
        assert whole["total_matches"] == 1
        assert [item["rel_path"] for item in whole["merged_results"]] == [
            "Journals/2026/03/life-index_2026-03-09_001.md"
        ]
        assert "fts_min_hits_excluded" not in whole["performance"]
