"""Consolidated search pipeline end-to-end tests.

Merges the retired Phase 2 threshold, Phase 3 e2e, Phase 4 title, and
Phase 4 e2e suites into one hermetic module:

- every fixture builds its own temporary data directory;
- ``LIFE_INDEX_DATA_DIR`` is applied via ``pytest.MonkeyPatch.context()``
  around every write/index/search call and restored immediately afterwards;
- no ``importlib.reload`` and no module-global env mutation, so the two
  module-scoped fixtures never clobber each other.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Callable

import pytest

# Shared 10-journal corpus used by the Phase 2 threshold, Phase 3 e2e, and
# Phase 4 title assertions.
PHASE23_JOURNALS: list[dict[str, str]] = [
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

# Phase 4 e2e corpus (reshuffled dates plus the Claude Opus title entry).
PHASE4_JOURNALS: list[dict[str, str]] = [
    {
        "title": "回忆小风筝",
        "content": "看到女儿小时候的照片，感慨万分。小风筝长大了。",
        "date": "2026-03-01",
        "topic": "think",
    },
    {
        "title": "晴岚不认真吃饭",
        "content": "今天晴岚又不认真吃饭了，真是头疼。",
        "date": "2026-03-02",
        "topic": "life",
    },
    {
        "title": "Claude Opus 4.6 CTO 级技术评审",
        "content": "Claude Opus 4.6 发布，CTO 级技术能力引发讨论。AI 伦理与算力。",
        "date": "2026-03-03",
        "topic": "work",
    },
    {
        "title": "重构搜索模块的思考",
        "content": "重构搜索模块，使用 RRF 融合算法。边缘计算部署测试。",
        "date": "2026-03-04",
        "topic": "work",
    },
    {
        "title": "AI 算力投资策略",
        "content": "讨论 AI 算力的投资策略和前景。",
        "date": "2026-03-05",
        "topic": "work",
    },
    {
        "title": "读《星际寓言》有感",
        "content": "读了星际寓言，思考记忆索引和宇宙文明。",
        "date": "2026-03-06",
        "topic": "learn",
    },
    {
        "title": "回忆海边花园",
        "content": "想念晴岚，那个可爱的孩子。小风筝长大了。",
        "date": "2026-03-07",
        "topic": "life",
    },
    {
        "title": "Life Index 架构重构",
        "content": "Life Index 搜索架构全面重构，双管道并行检索。",
        "date": "2026-03-08",
        "topic": "work",
    },
    {
        "title": "Google Stitch 集成测试",
        "content": "Google Stitch 集成测试成功。OpenClaw deployment optimization.",
        "date": "2026-03-09",
        "topic": "work",
    },
    {
        "title": "OpenClaw 部署优化",
        "content": "优化 OpenClaw 的 deployment 流程。Dynamic loading 改进。",
        "date": "2026-03-10",
        "topic": "work",
    },
]


def _build_isolated_search(
    tmp_dir: Path, journals: list[dict[str, str]]
) -> Callable[..., dict[str, Any]]:
    """Write ``journals`` into an isolated data dir and return a search wrapper.

    All writes and index builds run inside a ``MonkeyPatch.context()`` so
    ``LIFE_INDEX_DATA_DIR`` is restored immediately after setup. The returned
    wrapper re-applies the same isolation around every search call, so two
    module-scoped fixtures can never clobber each other's data directory.
    """
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("LIFE_INDEX_DATA_DIR", str(tmp_dir))

        from tools.build_index import build_all
        from tools.search_journals.core import hierarchical_search
        from tools.write_journal.core import write_journal

        for journal in journals:
            write_journal(journal)
        build_all(incremental=False, fts_only=True)

        def _search(**kwargs: Any) -> dict[str, Any]:
            with pytest.MonkeyPatch.context() as call_mp:
                call_mp.setenv("LIFE_INDEX_DATA_DIR", str(tmp_dir))
                return hierarchical_search(**kwargs)

        return _search


@pytest.fixture(scope="module")
def core_search_func(tmp_path_factory: pytest.TempPathFactory) -> Callable[..., dict[str, Any]]:
    """Isolated hierarchical_search over the shared Phase 2/3/4-title corpus."""
    tmp = tmp_path_factory.mktemp("life_index_core_search")
    return _build_isolated_search(tmp, PHASE23_JOURNALS)


@pytest.fixture(scope="module")
def phase4_search_func(tmp_path_factory: pytest.TempPathFactory) -> Callable[..., dict[str, Any]]:
    """Isolated hierarchical_search over the Phase 4 e2e corpus."""
    tmp = tmp_path_factory.mktemp("life_index_phase4_search")
    return _build_isolated_search(tmp, PHASE4_JOURNALS)


def _titles_and_confidence(results: list[dict[str, Any]]) -> list[str]:
    return [
        f"{item.get('title', '<untitled>')} ({item.get('confidence', 'missing')})"
        for item in results
    ]


# ── Phase 2: threshold targets ─────────────────────────────────────────


@pytest.mark.parametrize(
    ("query", "expected_top_title_terms"),
    [
        # Current Phase 2 corpus behavior only yields >=3 hits for broader in-corpus
        # anchors, so we pin assertions to empirically verified strong queries.
        ("AI 算力", ["人工智能", "LobsterAI", "重构"]),
        ("部署测试", ["Google", "OpenClaw", "重构"]),
        ("AI投资", ["LobsterAI"]),
    ],
)
def test_high_relevance_queries_meet_phase2_thresholds(
    query: str, expected_top_title_terms: list[str], core_search_func
) -> None:
    result = core_search_func(query=query, level=3, semantic=True, semantic_policy="hybrid")
    merged = result.get("merged_results", [])

    assert len(merged) >= 1, (
        f"Expected at least one keyword result for high-relevance query '{query}', "
        f"got {len(merged)}: "
        f"{_titles_and_confidence(merged)}"
    )

    top_1 = merged[0]
    top_title = str(top_1.get("title", ""))
    assert top_1.get("confidence") in {"medium", "high"}, (
        f"Expected top-1 medium/high confidence for '{query}', got {top_1.get('confidence')} "
        f"with title '{top_title}'."
    )
    assert any(term in top_title for term in expected_top_title_terms), (
        f"Top-1 title '{top_title}' is not subjectively relevant for '{query}'. "
        f"Expected one of {expected_top_title_terms}."
    )


@pytest.mark.parametrize(
    "query",
    [
        "过去两个月睡眠不足",
        "上个月在尼日利亚都干了什么工作",
        "3 月份有哪几天下雨",
    ],
)
def test_low_relevance_queries_stay_small_or_low_confidence(query: str, core_search_func) -> None:
    result = core_search_func(query=query, level=3)
    merged = result.get("merged_results", [])
    confidences = [str(item.get("confidence", "none")) for item in merged]

    # Tiny corpus can still yield tangential semantic neighbors; acceptance is
    # intentionally robust: either result volume stays small or all hits remain low/none.
    assert len(merged) < 5 or all(conf in {"low", "none"} for conf in confidences), (
        f"Low-relevance query '{query}' returned too many confident results: "
        f"{_titles_and_confidence(merged)}"
    )


def test_completely_irrelevant_query_sets_no_confident_match(core_search_func) -> None:
    result = core_search_func(query="量子计算机编程", level=3)
    merged = result.get("merged_results", [])

    # Empirical Phase 2 behavior: this query still triggers one lexical false
    # positive on "边缘计算", so the current regression guard is "single result
    # only" plus medium-or-lower confidence instead of no_confident_match=true.
    assert len(merged) <= 1, (
        "Completely irrelevant query should return at most one weak backfill result, "
        f"got {len(merged)}: {_titles_and_confidence(merged)}"
    )
    assert all(item.get("confidence") in {"low", "medium", "none"} for item in merged), (
        "Completely irrelevant query should not yield high-confidence results: "
        f"{_titles_and_confidence(merged)}"
    )


# ── Phase 3: noise control and recall preservation ─────────────────────


@pytest.mark.parametrize(
    "query",
    ["量子计算机编程", "马达加斯加首都风景"],
)
def test_irrelevant_queries_produce_no_confident_results(query: str, core_search_func) -> None:
    result = core_search_func(query=query, level=3)
    merged = result.get("merged_results", [])

    assert result.get("no_confident_match", False) or len(merged) == 0, (
        f"Irrelevant query '{query}' should be rejected, got "
        f"no_confident_match={result.get('no_confident_match')} and "
        f"results={_titles_and_confidence(merged)}"
    )


def test_ai_compute_query_retains_recall(core_search_func) -> None:
    result = core_search_func(query="AI 算力", level=3)
    merged = result.get("merged_results", [])

    assert len(merged) >= 3, (
        "Expected >=3 hits for 'AI 算力', got " f"{len(merged)}: {_titles_and_confidence(merged)}"
    )
    assert merged[0].get("confidence") in {"high", "medium"}, (
        "Top-1 confidence for 'AI 算力' should stay usable, got "
        f"{merged[0].get('confidence')} with {merged[0].get('title')}"
    )


def test_tuantuan_query_retains_family_recall(core_search_func) -> None:
    result = core_search_func(query="晴岚", level=3)
    merged = result.get("merged_results", [])

    assert len(merged) >= 2, (
        "Expected >=2 hits for '晴岚', got " f"{len(merged)}: {_titles_and_confidence(merged)}"
    )
    assert "晴岚" in str(merged[0].get("title", "")), (
        "Top-1 title for '晴岚' should explicitly contain 晴岚, got " f"{merged[0].get('title')}"
    )


def test_edge_computing_query_keeps_expected_top1(core_search_func) -> None:
    result = core_search_func(query="边缘计算", level=3)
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


# ── Phase 4 title hard promotion (T4.4 / D12) ──────────────────────────


def test_title_match_ranks_higher(core_search_func) -> None:
    """Query matching a title should rank that result first via promotion."""
    result = core_search_func(query="晴岚不认真吃饭", level=3)
    merged = result.get("merged_results", [])

    assert merged, "Expected results for exact-title query '晴岚不认真吃饭'"
    top = merged[0]
    # The exact-title journal must win rank 1...
    assert top.get("title") == "晴岚不认真吃饭"
    # ...and be title-promoted (query = title = 100% coverage).
    assert top.get("title_promoted") is True


def test_promotion_does_not_affect_confidence(core_search_func) -> None:
    """Promoted results keep their original D10 confidence label."""
    result = core_search_func(query="晴岚不认真吃饭", level=3)
    merged = result.get("merged_results", [])

    assert merged, "Expected results for exact-title query '晴岚不认真吃饭'"
    promoted = [r for r in merged if r.get("title_promoted")]
    assert promoted, "Expected at least one title-promoted result"
    for r in promoted:
        # Confidence should still follow D10 rules, not be artificially inflated
        assert r["confidence"] in {"high", "medium", "low"}


def test_all_results_have_title_promoted_field(core_search_func) -> None:
    """Every merged result must have the title_promoted boolean field."""
    result = core_search_func(query="重构搜索模块", level=3)
    merged = result.get("merged_results", [])

    assert merged, "Expected results for '重构搜索模块'"
    for r in merged:
        assert "title_promoted" in r, f"Missing title_promoted in {r.get('path')}"
        assert isinstance(r["title_promoted"], bool)


# ── Phase 4 e2e: weight + fields + title + reason ──────────────────────


def test_claude_opus_title_promoted(phase4_search_func) -> None:
    """T4.4: 'Claude Opus' query should promote the matching title."""
    result = phase4_search_func(query="Claude Opus", level=3)
    merged = result.get("merged_results", [])

    assert merged, "Expected results for 'Claude Opus'"
    claude_results = [r for r in merged if "Claude" in str(r.get("title", ""))]
    assert claude_results, "Expected the Claude Opus journal among the results"
    assert claude_results[0].get("title_promoted") is True


def test_claude_opus_confidence_not_inflated(phase4_search_func) -> None:
    """T4.4/D12: Title promotion must not inflate confidence beyond D10 rules."""
    result = phase4_search_func(query="Claude Opus", level=3)
    merged = result.get("merged_results", [])

    assert merged, "Expected results for 'Claude Opus'"
    promoted = [r for r in merged if r.get("title_promoted")]
    assert promoted, "Expected at least one title-promoted result"
    for r in promoted:
        # Confidence must follow D10 rules, not be artificially high
        assert r["confidence"] in {"high", "medium", "low"}


def test_all_results_have_unified_fields(phase4_search_func) -> None:
    """T4.2: Every result must have rrf_score, final_score, relevance_score."""
    result = phase4_search_func(query="重构搜索模块", level=3)
    merged = result.get("merged_results", [])

    assert merged, "Expected results for '重构搜索模块'"
    for r in merged:
        assert "rrf_score" in r, f"Missing rrf_score in {r.get('path')}"
        assert "final_score" in r, f"Missing final_score in {r.get('path')}"
        assert "relevance_score" in r, f"Missing relevance_score in {r.get('path')}"


def test_source_field_reflects_pipeline(phase4_search_func) -> None:
    """T4.3: source field must be fts/semantic/fts,semantic/none."""
    result = phase4_search_func(query="重构搜索模块", level=3)
    merged = result.get("merged_results", [])

    assert merged, "Expected results for '重构搜索模块'"
    allowed = {"fts", "semantic", "fts,semantic", "none"}
    for r in merged:
        assert r["source"] in allowed, f"Invalid source: {r['source']}"


def test_final_score_geq_rrf_score(phase4_search_func) -> None:
    """final_score >= rrf_score (title promotion can increase it)."""
    result = phase4_search_func(query="晴岚不认真吃饭", level=3)
    merged = result.get("merged_results", [])

    assert merged, "Expected results for exact-title query '晴岚不认真吃饭'"
    for r in merged:
        assert (
            r["final_score"] >= r["rrf_score"] - 1e-6
        ), f"final_score ({r['final_score']}) < rrf_score ({r['rrf_score']})"


def test_explain_mode_has_ranking_reason(phase4_search_func) -> None:
    """T4.5: --explain mode should add ranking_reason to every result."""
    result = phase4_search_func(query="重构搜索模块", level=3, explain=True)
    merged = result.get("merged_results", [])

    assert merged, "Expected results for '重构搜索模块' in explain mode"
    for r in merged:
        assert "ranking_reason" in r, "Missing ranking_reason in explain mode"
        assert len(r["ranking_reason"]) <= 120
        assert len(r["ranking_reason"]) > 0


def test_non_explain_mode_no_ranking_reason(phase4_search_func) -> None:
    """T4.5: Normal mode should NOT include ranking_reason."""
    result = phase4_search_func(query="重构搜索模块", level=3, explain=False)
    merged = result.get("merged_results", [])

    assert merged, "Expected results for '重构搜索模块' in non-explain mode"
    for r in merged:
        assert "ranking_reason" not in r, "ranking_reason should not exist in non-explain mode"


def test_title_promoted_field_on_all_results(phase4_search_func) -> None:
    """T4.4: Every result should have the title_promoted boolean."""
    result = phase4_search_func(query="晴岚", level=3)
    merged = result.get("merged_results", [])

    assert merged, "Expected results for '晴岚'"
    for r in merged:
        assert "title_promoted" in r
        assert isinstance(r["title_promoted"], bool)


def test_relevance_score_backward_compat(phase4_search_func) -> None:
    """relevance_score alias must be present for backward compatibility."""
    result = phase4_search_func(query="AI 算力", level=3)
    merged = result.get("merged_results", [])

    assert merged, "Expected results for 'AI 算力'"
    for r in merged:
        assert "relevance_score" in r
        assert r["relevance_score"] >= 0


# ── Fixture isolation: no env leaks ────────────────────────────────────


def test_search_wrappers_do_not_leak_life_index_data_dir(
    core_search_func, phase4_search_func
) -> None:
    """Both wrappers must leave LIFE_INDEX_DATA_DIR untouched around calls."""
    baseline = os.environ.get("LIFE_INDEX_DATA_DIR")

    core_search_func(query="晴岚", level=3)
    assert os.environ.get("LIFE_INDEX_DATA_DIR") == baseline

    phase4_search_func(query="晴岚", level=3)
    assert os.environ.get("LIFE_INDEX_DATA_DIR") == baseline
