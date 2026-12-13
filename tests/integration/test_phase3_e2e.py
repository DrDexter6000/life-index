#!/usr/bin/env python3
"""Phase 3 end-to-end assertions for noise control and recall preservation."""

from __future__ import annotations

import importlib
import os
import sys

import pytest

MODULES_TO_RELOAD = [
    "tools.lib.paths",
    "tools.lib.config",
    "tools.lib.metadata_cache",
    "tools.lib.entity_runtime",
    "tools.lib.search_index",
    "tools.lib.fts_update",
    "tools.lib.fts_search",
    "tools.search_journals.keyword_pipeline",
    "tools.search_journals.core",
    "tools.search_journals.ranking",
    "tools.search_journals.confidence",
    "tools.search_journals.stopwords",
]

TEST_JOURNALS = [
    {
        "title": "Life Index 架构重构",
        "content": "重构搜索模块，使用 RRF 融合算法。边缘计算部署测试。AI 算力优化。",
        "date": "2026-03-01",
        "topic": "work",
    },
    {
        "title": "回忆海边花园",
        "content": "想念晴岚，那个可爱的孩子。",
        "date": "2026-03-02",
        "topic": "life",
    },
    {
        "title": "回忆小风筝",
        "content": "看到女儿小时候的照片，感慨万分。小风筝长大了。",
        "date": "2026-03-03",
        "topic": "think",
    },
    {
        "title": "海边过生日",
        "content": "在重庆庆祝生日，记忆索引的思考。",
        "date": "2026-03-04",
        "topic": "life",
    },
    {
        "title": "晴岚不认真吃饭",
        "content": "今天晴岚又不认真吃饭了，真是头疼。",
        "date": "2026-03-05",
        "topic": "life",
    },
    {
        "title": "Google Stitch 集成测试",
        "content": "Google Stitch 集成测试成功。OpenClaw deployment optimization.",
        "date": "2026-03-06",
        "topic": "work",
    },
    {
        "title": "OpenClaw 部署优化",
        "content": "优化 OpenClaw 的 deployment 流程。Dynamic loading 改进。",
        "date": "2026-03-07",
        "topic": "work",
    },
    {
        "title": "读《星际寓言》有感",
        "content": "读了星际寓言，思考记忆索引和宇宙文明。",
        "date": "2026-03-08",
        "topic": "learn",
    },
    {
        "title": "人工智能伦理讨论",
        "content": "参加 AI 伦理讨论会，关于 AI 算力的道德问题。",
        "date": "2026-03-09",
        "topic": "think",
    },
    {
        "title": "LobsterAI 项目启动",
        "content": "LobsterAI 项目正式启动，AI 算力投资策略讨论。",
        "date": "2026-03-10",
        "topic": "work",
    },
]


@pytest.fixture(scope="module")
def search_func(tmp_path_factory: pytest.TempPathFactory):
    """Build isolated corpus and return hierarchical_search."""
    tmp = tmp_path_factory.mktemp("life_index_phase3_e2e")
    os.environ["LIFE_INDEX_DATA_DIR"] = str(tmp)

    for module_name in MODULES_TO_RELOAD:
        if module_name in sys.modules:
            importlib.reload(sys.modules[module_name])

    from tools.build_index import build_all
    from tools.search_journals.core import hierarchical_search
    from tools.write_journal.core import write_journal

    for journal in TEST_JOURNALS:
        write_journal(journal)

    build_all(incremental=False)
    return hierarchical_search


def _titles_and_confidence(results: list[dict]) -> list[str]:
    return [
        f"{item.get('title', '<untitled>')} ({item.get('confidence', 'missing')})"
        for item in results
    ]


@pytest.mark.parametrize(
    "query",
    ["量子计算机编程", "马达加斯加首都风景"],
)
def test_irrelevant_queries_produce_no_confident_results(query: str, search_func) -> None:
    result = search_func(query=query, level=3)
    merged = result.get("merged_results", [])

    assert result.get("no_confident_match", False) or len(merged) == 0, (
        f"Irrelevant query '{query}' should be rejected, got "
        f"no_confident_match={result.get('no_confident_match')} and "
        f"results={_titles_and_confidence(merged)}"
    )


def test_ai_compute_query_retains_recall(search_func) -> None:
    result = search_func(query="AI 算力", level=3)
    merged = result.get("merged_results", [])

    assert len(merged) >= 3, (
        "Expected >=3 hits for 'AI 算力', got " f"{len(merged)}: {_titles_and_confidence(merged)}"
    )
    assert merged[0].get("confidence") in {"high", "medium"}, (
        "Top-1 confidence for 'AI 算力' should stay usable, got "
        f"{merged[0].get('confidence')} with {merged[0].get('title')}"
    )


def test_tuantuan_query_retains_family_recall(search_func) -> None:
    result = search_func(query="晴岚", level=3)
    merged = result.get("merged_results", [])

    assert len(merged) >= 2, (
        "Expected >=2 hits for '晴岚', got " f"{len(merged)}: {_titles_and_confidence(merged)}"
    )
    assert "晴岚" in str(merged[0].get("title", "")), (
        "Top-1 title for '晴岚' should explicitly contain 晴岚, got " f"{merged[0].get('title')}"
    )


def test_edge_computing_query_keeps_expected_top1(search_func) -> None:
    result = search_func(query="边缘计算", level=3)
    merged = result.get("merged_results", [])

    assert len(merged) >= 1, "Expected at least one result for '边缘计算'"
    assert merged[0].get("title") == "Life Index 架构重构", (
        "Top-1 for '边缘计算' regressed: " f"{_titles_and_confidence(merged)}"
    )


def test_english_cross_language_query_not_overfiltered_by_stopwords() -> None:
    from tools.search_journals.stopwords import filter_stopwords, is_stopword

    filtered = filter_stopwords(["missing", "my", "daughter"])

    assert not is_stopword("missing")
    assert not is_stopword("daughter")
    assert (
        "missing" in filtered and "daughter" in filtered
    ), f"Core English content words were filtered out: {filtered}"
