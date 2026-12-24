#!/usr/bin/env python3
"""FTS query strategy verification tests for Batch 2."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest


class TestFTSStrategy:
    def test_whitespace_query_skips_l3_search(self) -> None:
        """纯空白查询应在进入 FTS/L3 前直接短路为空结果。"""
        from tools.search_journals.keyword_pipeline import run_keyword_pipeline

        with patch("tools.search_journals.keyword_pipeline.search_l2_metadata") as mock_l2:
            with patch("tools.lib.search_index.search_fts") as mock_fts:
                with patch("tools.search_journals.keyword_pipeline.search_l3_content") as mock_l3:
                    mock_l2.return_value = {
                        "results": [],
                        "truncated": False,
                        "total_available": 0,
                    }

                    _, _, l3_results, _, _, _ = run_keyword_pipeline(query="   ", use_index=True)

        assert mock_fts.call_count == 0
        assert mock_l3.call_count == 0
        assert l3_results == []

    def test_punctuation_only_query_skips_l3_search(self) -> None:
        """纯标点查询应视为无有效 query，而不是回退成全文扫描。"""
        from tools.search_journals.keyword_pipeline import run_keyword_pipeline

        with patch("tools.search_journals.keyword_pipeline.search_l2_metadata") as mock_l2:
            with patch("tools.lib.search_index.search_fts") as mock_fts:
                with patch("tools.search_journals.keyword_pipeline.search_l3_content") as mock_l3:
                    mock_l2.return_value = {
                        "results": [],
                        "truncated": False,
                        "total_available": 0,
                    }

                    _, _, l3_results, _, _, _ = run_keyword_pipeline(query="！！！", use_index=True)

        assert mock_fts.call_count == 0
        assert mock_l3.call_count == 0
        assert l3_results == []

    def test_lowercase_and_not_treated_as_operator(self) -> None:
        """Natural-language 'and'/'or'/'not' must NOT be treated as FTS operators (B-2)."""
        from tools.search_journals.keyword_pipeline import _has_explicit_fts_operator

        assert _has_explicit_fts_operator("how and why") is False
        assert _has_explicit_fts_operator("this or that") is False
        assert _has_explicit_fts_operator("not available") is False

    def test_uppercase_and_or_not_still_operators(self) -> None:
        """Upper-case AND/OR/NOT must still be treated as FTS operators."""
        from tools.search_journals.keyword_pipeline import _has_explicit_fts_operator

        assert _has_explicit_fts_operator("team AND project") is True
        assert _has_explicit_fts_operator("team OR project") is True
        assert _has_explicit_fts_operator("team NOT project") is True


def _expression(query: str, **kwargs) -> str:
    """The expression the pipeline hands to the index for this query."""
    from tools.search_journals.keyword_pipeline import run_keyword_pipeline

    nothing = {"results": [], "truncated": False, "total_available": 0}
    with (
        patch("tools.search_journals.keyword_pipeline.search_l2_metadata", return_value=nothing),
        patch("tools.lib.search_index.search_fts", return_value=[]) as search_fts,
        patch("tools.search_journals.keyword_pipeline.search_l3_content", return_value=[]),
    ):
        run_keyword_pipeline(query=query, use_index=True, **kwargs)
    assert search_fts.call_count == 1
    return search_fts.call_args.args[0]


class TestQueryToExpression:
    @pytest.mark.parametrize(
        ("query", "expected"),
        [
            ("团队", '"团队"'),
            ("「晴岚」！", '"晴岚"'),
            ("团队 建设", '"团队" OR "建设"'),
            ("Life Index 2.0", '"Life" OR "Index" OR "2.0"'),
            ('"团队建设"', '"团队建设"'),
            ("how and why", '"why"'),
        ],
    )
    def test_words_of_a_plain_query_are_alternatives(self, query: str, expected: str) -> None:
        assert _expression(query) == expected

    def test_neighbouring_characters_are_searched_whatever_the_word_cut_is(self) -> None:
        terms = _expression("回忆海边花园").split(" OR ")

        assert {f'"{pair}"' for pair in ("回忆", "忆海", "海边", "边花", "花园")} <= set(terms)

    def test_other_wordings_are_searched_as_written(self) -> None:
        assert _expression("团队", also_terms=["core crew", "班子"]) == (
            '"团队" OR "core crew" OR "班子"'
        )

    @pytest.mark.parametrize("query", ["团队 OR 建设", "北京 AND 上海", "alpha NOT beta"])
    def test_operators_typed_by_the_user_are_kept(self, query: str) -> None:
        assert _expression(query) == query

    def test_literals_inside_an_expression_are_quoted_and_joined(self) -> None:
        assert _expression('("Life Index" OR LI) 2026-01-15 colon:value') == (
            '("Life Index" OR LI) AND "2026-01-15" AND "colon:value"'
        )
        assert _expression("(Life Index OR life-index)") == '(Life AND "Index" OR "life-index")'


class TestFtsLiteralEscapingAndBudget:
    """FTS5 literal escaping, explicit AND joining, and structural bounding."""

    def test_quote_fts_token_handles_specials_and_reserved_names(self) -> None:
        from tools.search_journals.keyword_pipeline import _quote_fts_token

        assert _quote_fts_token("multi word alias") == '"multi word alias"'
        assert _quote_fts_token("colon:alias") == '"colon:alias"'
        assert _quote_fts_token("star*alias") == '"star*alias"'
        assert _quote_fts_token('quote"alias') == '"quote""alias"'
        assert _quote_fts_token("dash-alias") == '"dash-alias"'
        assert _quote_fts_token("dot.alias") == '"dot.alias"'
        assert _quote_fts_token("paren(alias)") == '"paren(alias)"'
        assert _quote_fts_token("Index") == '"Index"'
        assert _quote_fts_token('"already quoted phrase"') == '"already quoted phrase"'
        assert _quote_fts_token("plain") == "plain"

    def test_bounded_match_query_never_breaks_groups_phrases_or_operators(self) -> None:
        from tools.lib.fts_search import (
            MAX_FTS_MATCH_QUERY_CHARS,
            MAX_FTS_MATCH_QUERY_TOKENS,
            _bounded_match_query,
        )

        aliases = " OR ".join(f"Alias{n}" for n in range(MAX_FTS_MATCH_QUERY_TOKENS // 6))
        grouped = " AND ".join(f'("Multi Word {i}" OR {aliases})' for i in range(4))
        assert len(grouped.split()) > MAX_FTS_MATCH_QUERY_TOKENS
        bounded = _bounded_match_query(grouped)
        assert len(bounded.split()) <= MAX_FTS_MATCH_QUERY_TOKENS
        assert len(bounded) <= MAX_FTS_MATCH_QUERY_CHARS
        assert bounded.count("(") == bounded.count(")")
        assert bounded.count('"') % 2 == 0
        assert not bounded.startswith(("AND ", "OR ", "NOT "))
        assert not bounded.endswith((" AND", " OR", " NOT"))
        for i in range(4):
            assert f'"Multi Word {i}"' in bounded

        long_phrases = " AND ".join(
            f'("Long Phrase {i} ' + "x" * (MAX_FTS_MATCH_QUERY_CHARS // 3) + '" OR Alt)'
            for i in range(4)
        )
        assert len(long_phrases) > MAX_FTS_MATCH_QUERY_CHARS
        bounded_chars = _bounded_match_query(long_phrases)
        assert len(bounded_chars) <= MAX_FTS_MATCH_QUERY_CHARS
        assert bounded_chars.count("(") == bounded_chars.count(")")
        assert bounded_chars.count('"') % 2 == 0
        assert not bounded_chars.endswith((" AND", " OR", " NOT"))

        huge_phrase = '"' + "z" * (MAX_FTS_MATCH_QUERY_CHARS + 1) + '"'
        assert _bounded_match_query(huge_phrase) == ""

        assert _bounded_match_query("alpha AND") == "alpha"
        assert _bounded_match_query("OR alpha") == "alpha"

    def test_pipeline_fts_error_is_surfaced_and_l3_fallback_runs(
        self, isolated_data_dir: Path, caplog
    ) -> None:
        import logging
        import sqlite3

        from tools.search_journals.keyword_pipeline import run_keyword_pipeline

        month_dir = isolated_data_dir / "Journals" / "2026" / "04"
        month_dir.mkdir(parents=True, exist_ok=True)
        (month_dir / "life-index_2026-04-09_001.md").write_text(
            "---\ntitle: Fallback Entry\ndate: 2026-04-09\ntopic: [work]\n---\n\n"
            "fallbackneedle lives here.\n",
            encoding="utf-8",
        )

        with (
            patch(
                "tools.search_journals.keyword_pipeline.search_l2_metadata",
                return_value={"results": [], "truncated": False, "total_available": 0},
            ),
            patch(
                "tools.lib.search_index.search_fts",
                side_effect=sqlite3.OperationalError('fts5: syntax error near ""'),
            ),
            caplog.at_level(logging.ERROR),
        ):
            _, _, l3_results, _, _, perf = run_keyword_pipeline(
                query="fallbackneedle",
                use_index=True,
                fts_min_relevance=0,
                index_signature_current=True,
            )

        assert perf["fts_error"] == 1.0
        assert "syntax error" in caplog.text.lower()
        assert "Fallback Entry" in {item["title"] for item in l3_results}

    def test_core_diagnostics_report_fts_error(self, isolated_data_dir: Path) -> None:
        from tools.lib.index_freshness import FreshnessReport
        from tools.search_journals.core import hierarchical_search

        fresh_report = FreshnessReport(
            fts_fresh=True,
            vector_fresh=True,
            overall_fresh=True,
            issues=[],
        )
        with (
            patch(
                "tools.search_journals.core.run_keyword_pipeline",
                return_value=(
                    [],
                    [],
                    [],
                    False,
                    0,
                    {
                        "l1_time_ms": 0.0,
                        "l2_time_ms": 0.0,
                        "l3_time_ms": 0.0,
                        "fts_error": 1.0,
                    },
                ),
            ),
            patch(
                "tools.lib.index_freshness.check_full_freshness",
                return_value=fresh_report,
            ),
            patch("tools.lib.pending_writes.has_pending", return_value=False),
        ):
            result = hierarchical_search(query="fts error probe", level=3, explain=True)

        assert any("fts_query_error" in warning for warning in result["warnings"])
        assert result["diagnostics"]["fts_error"] is True
        assert result["diagnostics"]["fallback_path"] == "content_scan"


class TestMultiSynonymOrAndJiebaQuiet:
    """M2.2 regressions: uppercase OR multi-synonym recall & quiet jieba logger."""

    def test_jieba_module_sets_warning_log_level(self) -> None:
        import logging

        from tools.lib import chinese_tokenizer

        chinese_tokenizer.reset_tokenizer_state()
        jieba_mod = chinese_tokenizer._get_jieba_module()
        assert jieba_mod.default_logger.level >= logging.WARNING

    def test_search_help_documents_uppercase_or_syntax(self) -> None:
        import subprocess
        import sys

        proc = subprocess.run(
            [sys.executable, "-m", "tools.search_journals", "--help"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        assert proc.returncode == 0
        assert "OR" in proc.stdout

    def test_uppercase_or_query_recalls_multiple_synonyms_in_one_call(
        self, isolated_data_dir: Path
    ) -> None:
        from tools.lib.search_index import update_index
        from tools.search_journals.core import hierarchical_search

        jdir = isolated_data_dir / "Journals" / "2026" / "04"
        jdir.mkdir(parents=True, exist_ok=True)
        (jdir / "life-index_2026-04-01_001.md").write_text(
            "---\ntitle: Trip A\ndate: 2026-04-01\ntopic: [life]\n---\n\n计划下个月回国看家人。\n",
            encoding="utf-8",
        )
        (jdir / "life-index_2026-04-02_001.md").write_text(
            "---\ntitle: Trip B\ndate: 2026-04-02\ntopic: [life]\n---\n\n十月份回去治了牙齿。\n",
            encoding="utf-8",
        )
        (jdir / "life-index_2026-04-03_001.md").write_text(
            "---\ntitle: Unrelated\ndate: 2026-04-03\ntopic: [work]\n---\n\n今天写了一天代码。\n",
            encoding="utf-8",
        )
        assert update_index(incremental=False)["success"] is True

        res = hierarchical_search(query="回国 OR 回家 OR 回去")
        assert res["success"] is True
        assert res["retrieval_coverage"]["status"] == "complete"
        titles = {item["title"] for item in res["merged_results"]}
        assert {"Trip A", "Trip B"}.issubset(titles)
        assert "Unrelated" not in titles
