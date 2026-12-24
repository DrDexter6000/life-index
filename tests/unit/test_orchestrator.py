"""Deterministic smart-search orchestrator unit tests."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest

from tools.search_journals.coverage import (
    build_retrieval_coverage,
)
from tools.search_journals.orchestrator import SmartSearchOrchestrator


def _search_result(count: int = 2) -> dict[str, Any]:
    items = [
        {
            "path": f"Journals/2026/03/life-index_2026-03-0{index}_001.md",
            "rel_path": f"Journals/2026/03/life-index_2026-03-0{index}_001.md",
            "title": f"Test Entry {index}",
            "date": f"2026-03-0{index}",
            "snippet": f"snippet {index}",
            "source": "fts",
            "relevance": 90 - index * 10,
            "fts_score": float(90 - index * 10),
            "semantic_score": 0.0,
            "rrf_score": float(90 - index * 10),
            "final_score": float(90 - index * 10),
            "search_rank": index,
            "confidence": "high" if index == 1 else "medium",
            "metadata": {
                "topic": "test",
                "location": "Beijing",
                "abstract": f"Abstract for entry {index}.",
            },
        }
        for index in range(1, count + 1)
    ]
    return {
        "success": True,
        "query_params": {"query": "test", "expanded_query": "test expanded"},
        "merged_results": items,
        "semantic_results": [],
        "total_available": count,
        "has_more": False,
        "no_confident_match": count == 0,
        "performance": {"total_time_ms": 42.0},
    }


def _domain_payload(result: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in result.items() if key != "performance"}


def test_orchestrator_exposes_only_deterministic_pipeline_boundary() -> None:
    orch = SmartSearchOrchestrator()
    assert hasattr(orch, "rewrite_query")
    assert hasattr(orch, "execute_search")
    assert hasattr(orch, "search")
    assert not hasattr(orch, "post_filter_and_summarize")
    assert not hasattr(orch, "synthesize_answer")


def test_data_minimization_limit_is_preserved() -> None:
    from tools.lib.search_constants import ORCHESTRATOR_MAX_CANDIDATES

    assert ORCHESTRATOR_MAX_CANDIDATES == 15


def test_search_returns_agent_ready_deterministic_schema() -> None:
    with patch(
        "tools.search_journals.orchestrator._get_search_fn",
        return_value=lambda **kwargs: _search_result(1),
    ):
        result = SmartSearchOrchestrator().search("晴岚")

    assert result["agent_unavailable"] is True
    assert result["smart_search_mode"] == "deterministic_scaffold"
    assert result["summary"] == ""
    assert result["citations"] == []
    assert result["agent_decisions"] == []
    assert result["agent_instructions"]["role"] == "calling_agent"
    assert result["answer_scaffold"]["citation_policy"] == "cite_only_returned_results"


def test_search_bounds_candidates_without_changing_order() -> None:
    raw = _search_result(20)
    with patch(
        "tools.search_journals.orchestrator._get_search_fn",
        return_value=lambda **kwargs: raw,
    ):
        result = SmartSearchOrchestrator().search("test")

    assert len(result["filtered_results"]) == 15
    assert result["filtered_results"] == raw["merged_results"][:15]
    assert result["performance"]["total_available"] == 20


@pytest.mark.parametrize(
    "question",
    ["我和女儿去年夏天在海边做了什么", "第一天上学", "很长的问题 " * 60],
)
def test_the_whole_question_is_searched_once_as_asked(question: str) -> None:
    calls: list[dict[str, Any]] = []

    def search(**kwargs: Any) -> dict[str, Any]:
        calls.append(kwargs)
        return _search_result(1)

    with patch("tools.search_journals.orchestrator._get_search_fn", return_value=search):
        result = SmartSearchOrchestrator().search(question)

    # Neither cut into a few words, nor shortened, nor narrowed to a guessed date.
    assert calls == [{"query": question}]
    assert result["query_plan"]["sub_queries"] == [question]


def test_other_wordings_are_added_to_the_question_not_put_in_its_place() -> None:
    calls: list[dict[str, Any]] = []

    def search(**kwargs: Any) -> dict[str, Any]:
        calls.append(kwargs)
        return _search_result(1)

    with patch("tools.search_journals.orchestrator._get_search_fn", return_value=search):
        result = SmartSearchOrchestrator().search("看电影", also=["影院", "movie"])

    assert calls == [{"query": "看电影", "also": ["影院", "movie"]}]
    assert result["query_plan"]["sub_queries"] == ["看电影", "影院", "movie"]


def test_the_overview_opens_the_response() -> None:
    with patch(
        "tools.search_journals.orchestrator._get_search_fn",
        return_value=lambda **kwargs: _phase2a_child(_phase2a_items(20)),
    ):
        result = SmartSearchOrchestrator().search("phase2a")

    assert list(result)[:2] == ["success", "overview"]
    assert result["overview"]["total_matches"] == 20
    assert result["overview"]["next_offset"] == result["retrieval_coverage"]["next_offset"] == 15


def test_default_search_has_no_evidence_pack_or_internal_raw_results() -> None:
    with patch(
        "tools.search_journals.orchestrator._get_search_fn",
        return_value=lambda **kwargs: _search_result(),
    ):
        result = SmartSearchOrchestrator().search("test")

    assert "evidence_pack" not in result
    assert "raw_results" not in result


def test_include_evidence_preserves_raw_candidate_evidence() -> None:
    with patch(
        "tools.search_journals.orchestrator._get_search_fn",
        return_value=lambda **kwargs: _search_result(5),
    ):
        result = SmartSearchOrchestrator().search("test", include_evidence=True)

    assert len(result["evidence_pack"]["items"]) == 5
    assert result["evidence_pack"]["total_available"] == 5
    assert result["performance"]["evidence_build_ms"] >= 0


def test_include_evidence_empty_results_produces_valid_empty_pack() -> None:
    with patch(
        "tools.search_journals.orchestrator._get_search_fn",
        return_value=lambda **kwargs: _search_result(0),
    ):
        result = SmartSearchOrchestrator().search("missing", include_evidence=True)

    assert result["evidence_pack"]["items"] == []
    assert result["evidence_pack"]["total_available"] == 0
    assert result["evidence_pack"]["no_confident_match"] is True


def test_evidence_build_failure_is_best_effort() -> None:
    with (
        patch(
            "tools.search_journals.orchestrator._get_search_fn",
            return_value=lambda **kwargs: _search_result(1),
        ),
        patch(
            "tools.evidence.adapter.extract_evidence_from_orchestrator",
            side_effect=RuntimeError("build failed"),
        ),
    ):
        result = SmartSearchOrchestrator().search("test", include_evidence=True)

    assert result["success"] is True
    assert "evidence_pack" not in result
    assert result["performance"]["evidence_error"] == "build failed"


def test_synthesize_compatibility_argument_is_exact_domain_noop() -> None:
    with patch(
        "tools.search_journals.orchestrator._get_search_fn",
        return_value=lambda **kwargs: _search_result(1),
    ):
        ordinary = SmartSearchOrchestrator().search("test")
        compatibility = SmartSearchOrchestrator().search("test", synthesize=True)

    assert _domain_payload(ordinary) == _domain_payload(compatibility)
    assert "answer" not in compatibility
    assert "synthesis_ms" not in compatibility["performance"]


def test_aggregate_delegation_preserves_public_scaffold(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LIFE_INDEX_TIME_ANCHOR", "2026-05-13")
    aggregate = {
        "success": True,
        "command": "aggregate",
        "unit": "day",
        "predicate": {"type": "entry_time_after"},
        "result": {"count": 0},
    }
    with (
        patch("tools.aggregate.core.run_aggregate", return_value=aggregate),
        patch(
            "tools.search_journals.orchestrator._get_search_fn",
            return_value=lambda **kwargs: _search_result(1),
        ),
    ):
        result = SmartSearchOrchestrator().search("过去60天我有多少天晚睡")

    assert result["aggregate_result"] == aggregate
    assert result["smart_search_mode"] == "deterministic_aggregate"
    assert result["filtered_results"][0]["title"] == "Test Entry 1"
    assert result["agent_unavailable"] is True
    assert "answer" not in result


def test_aggregate_failure_falls_back_to_deterministic_search(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LIFE_INDEX_TIME_ANCHOR", "2026-05-13")
    with (
        patch("tools.aggregate.core.run_aggregate", side_effect=RuntimeError("boom")),
        patch(
            "tools.search_journals.orchestrator._get_search_fn",
            return_value=lambda **kwargs: _search_result(1),
        ),
    ):
        result = SmartSearchOrchestrator().search("过去60天我有多少天晚睡")

    assert "aggregate_result" not in result
    assert result["filtered_results"][0]["title"] == "Test Entry 1"


# ── Phase 2A: honest smart-search coverage and continuation ────────────────
#
# The T2 continuation assertions below are copied mechanically from the Phase 0
# read-only evidence commit (36fd6a16 :: test_search_coverage_phase0_contract.py)
# and keep walking RED -> GREEN as the smart-search surface materializes the
# coverage contract. The remaining tests lock the Phase 2A behavior slices:
# window honesty, child-coverage propagation, child-failure partiality,
# provenance across pages, and single-authority compat projections.


def _is_int(value: Any) -> bool:
    """An actual int, excluding the bool subtype."""
    return isinstance(value, int) and not isinstance(value, bool)


def _is_coverage_object(obj: Any) -> bool:
    """Match the strongly-typed ``retrieval_coverage.v1`` field set."""
    if not isinstance(obj, dict):
        return False
    if obj.get("schema_version") != "retrieval_coverage.v1":
        return False
    return (
        obj.get("status") in {"complete", "partial"}
        and _is_int(obj.get("observed_total"))
        and _is_int(obj.get("returned"))
        and (obj.get("next_offset") is None or _is_int(obj.get("next_offset")))
        and isinstance(obj.get("partial_reasons"), list)
        and isinstance(obj.get("limits_applied"), list)
    )


def find_coverage(envelope: Any) -> dict[str, Any] | None:
    """Recursively locate the retrieval-coverage object, if present."""
    if isinstance(envelope, dict):
        if _is_coverage_object(envelope):
            return envelope
        for value in envelope.values():
            found = find_coverage(value)
            if found is not None:
                return found
    elif isinstance(envelope, list):
        for value in envelope:
            found = find_coverage(value)
            if found is not None:
                return found
    return None


def _require_complete_coverage(envelope: Any) -> None:
    """A complete retrieval must prove it via ``retrieval_coverage.v1``."""
    coverage = find_coverage(envelope)
    assert coverage is not None, "retrieval coverage (retrieval_coverage.v1) is missing"
    assert coverage["status"] == "complete"
    assert coverage["observed_total"] == coverage["returned"]
    assert coverage["next_offset"] is None
    assert coverage["partial_reasons"] == []
    assert coverage["limits_applied"] == []


def _result_identity(item: dict[str, Any]) -> str:
    """Stable comparable identity for a candidate (matches orchestrator dedup)."""
    for key in ("rel_path", "path", "title"):
        value = item.get(key)
        if value:
            return str(value)
    return ""


def _continuation_item(index: int) -> dict[str, Any]:
    path = f"Journals/2026/01/life-index_2026-01-{index + 1:02d}_001.md"
    return {
        "rel_path": path,
        "path": path,
        "title": f"continuation note {index}",
        "date": f"2026-01-{index + 1:02d}",
        "rrf_score": 1.0 - index * 0.01,
        "source": "fts",
        "confidence": "high",
    }


def test_t2_executable_continuation_via_public_smart_search(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pagination must continue through the public smart-search entry.

    The first page goes through ``SmartSearchOrchestrator.search``. If it
    delivers the whole population at once it must prove complete coverage; otherwise
    the page must carry a structured integer ``next_offset`` (a bare ``has_more``
    flag is not a continuation) and the second page must be fetched through the
    public ``search(..., offset=next_offset)`` entry, never by calling the fake
    directly.
    """
    import tools.search_journals.orchestrator as orchestrator

    population_size = 20
    page_size = 5  # below ORCHESTRATOR_MAX_CANDIDATES and below the population
    population = [_continuation_item(i) for i in range(population_size)]

    def fake_search(query=None, *, offset=None, **_kwargs):
        start = int(offset) if offset else 0
        page = [dict(item) for item in population[start : start + page_size]]
        return {
            "success": True,
            "query_params": {"query": query or ""},
            "merged_results": page,
            "semantic_results": [],
            "total_available": population_size,
            "total_found": len(page),
            "has_more": (start + len(page)) < population_size,
            "performance": {"total_time_ms": 0.0},
            "warnings": [],
        }

    # Offset-aware fake stays installed until teardown.
    monkeypatch.setattr(orchestrator, "_search_fn", fake_search)

    query = "continuationtoken"
    page_one = SmartSearchOrchestrator().search(query, include_evidence=True)
    first_count = len(page_one["filtered_results"])

    # A one-shot complete delivery must prove complete coverage (no bare return).
    if first_count >= population_size:
        _require_complete_coverage(page_one)
        return

    # Otherwise the page must carry a structured integer continuation offset
    # equal to the number already returned (a bare has_more flag is not enough).
    coverage = find_coverage(page_one)
    assert coverage is not None, "smart-search page lacks structured retrieval coverage"
    next_offset = coverage["next_offset"]
    assert _is_int(next_offset), "continuation offset must be an integer, not a bare has_more flag"
    assert next_offset == first_count

    # The continuation must execute through the PUBLIC smart-search entry (an
    # offset/continuation parameter), never by calling the fake directly.
    page_two = SmartSearchOrchestrator().search(query, include_evidence=True, offset=next_offset)
    page_one_ids = {_result_identity(item) for item in page_one["filtered_results"]}
    page_two_ids = {_result_identity(item) for item in page_two["filtered_results"]}
    assert page_two_ids, "continuation returned no new evidence"
    assert not (page_two_ids & page_one_ids), "continuation re-returned page one evidence"


def _phase2a_child(
    items: list[dict[str, Any]],
    *,
    coverage: dict[str, Any] | None = None,
    has_more: bool = False,
    success: bool = True,
) -> dict[str, Any]:
    """Build a child result shaped like the real retrieval layer output.

    ``merged_results`` carries the full admitted set (the retrieval layer never
    truncates) with the coverage authority plus its legacy projections. Override
    ``coverage`` to model a partial child, or drop ``success`` to model failure.
    """
    if coverage is None:
        coverage = build_retrieval_coverage(observed_total=len(items), returned=len(items))
    return {
        "success": success,
        "query_params": {"query": "child"},
        "merged_results": items,
        "semantic_results": [],
        "total_available": coverage["observed_total"],
        "total_matches": coverage["observed_total"],
        "total_found": coverage["returned"],
        "has_more": has_more,
        "no_confident_match": not items,
        "performance": {"total_time_ms": 1.0},
        "warnings": [],
        "retrieval_coverage": coverage,
    }


def _phase2a_items(count: int, *, prefix: str = "Journals/2026/02") -> list[dict[str, Any]]:
    return [
        {
            "path": f"{prefix}/life-index_2026-02-{index + 1:02d}_001.md",
            "rel_path": f"{prefix}/life-index_2026-02-{index + 1:02d}_001.md",
            "title": f"Phase2A Entry {index}",
            "date": f"2026-02-{index + 1:02d}",
            "snippet": f"snippet {index}",
            "source": "fts",
            "rrf_score": float(100 - index),
            "confidence": "high" if index % 2 == 0 else "medium",
        }
        for index in range(count)
    ]


# Slice 1: single-query window honesty + executable continuation (R1)


def test_single_query_over_window_carries_partial_coverage_and_next_offset() -> None:
    """First page returns 15 items but proves the remainder via coverage."""
    child = _phase2a_child(_phase2a_items(20))
    with patch(
        "tools.search_journals.orchestrator._get_search_fn",
        return_value=lambda **kwargs: child,
    ):
        result = SmartSearchOrchestrator().search("phase2a")

    assert len(result["filtered_results"]) == 15
    coverage = result["retrieval_coverage"]
    assert _is_coverage_object(coverage)
    assert coverage["status"] == "partial"
    assert coverage["observed_total"] == 20
    assert coverage["returned"] == 15
    assert coverage["next_offset"] == 15
    assert "unread_page" in coverage["partial_reasons"]


def test_single_query_continuation_pages_are_disjoint_and_lossless() -> None:
    """Continuation via the public offset entry neither repeats nor omits."""
    child = _phase2a_child(_phase2a_items(20))
    expected = {item["rel_path"] for item in child["merged_results"]}
    with patch(
        "tools.search_journals.orchestrator._get_search_fn",
        return_value=lambda **kwargs: child,
    ):
        page_one = SmartSearchOrchestrator().search("phase2a")
        page_two = SmartSearchOrchestrator().search("phase2a", offset=15)

    page_one_ids = {_result_identity(item) for item in page_one["filtered_results"]}
    page_two_ids = {_result_identity(item) for item in page_two["filtered_results"]}
    assert len(page_one_ids) == 15
    assert page_two_ids
    assert not (page_one_ids & page_two_ids)
    assert page_one_ids | page_two_ids == expected
    final_coverage = page_two["retrieval_coverage"]
    assert final_coverage["next_offset"] is None
    # A final nonzero-offset page is still partial: it does not carry the whole set.
    assert final_coverage["status"] == "partial"
    assert "unread_page" in final_coverage["partial_reasons"]


def test_single_query_offset_past_end_returns_empty_window_without_cursor() -> None:
    """An offset beyond the observed set is empty and never loops the caller."""
    child = _phase2a_child(_phase2a_items(20))
    with patch(
        "tools.search_journals.orchestrator._get_search_fn",
        return_value=lambda **kwargs: child,
    ):
        result = SmartSearchOrchestrator().search("phase2a", offset=20)

    assert result["filtered_results"] == []
    coverage = result["retrieval_coverage"]
    assert coverage["returned"] == 0
    assert coverage["next_offset"] is None
    assert coverage["status"] == "partial"


def test_single_query_small_complete_set_proves_complete_coverage() -> None:
    child = _phase2a_child(_phase2a_items(3))
    with patch(
        "tools.search_journals.orchestrator._get_search_fn",
        return_value=lambda **kwargs: child,
    ):
        result = SmartSearchOrchestrator().search("phase2a")

    assert len(result["filtered_results"]) == 3
    _require_complete_coverage(result)


# Slice 4: child failure is honest partial, never success+complete (R4)


def test_single_query_child_failure_is_partial_not_fake_complete() -> None:
    failure = {
        "success": False,
        "error": {"code": "search_failed", "message": "synthetic failure"},
        "merged_results": [],
        "total_available": 0,
        "has_more": False,
        "performance": {"total_time_ms": 1.0},
    }
    with patch(
        "tools.search_journals.orchestrator._get_search_fn",
        return_value=lambda **kwargs: failure,
    ):
        result = SmartSearchOrchestrator().search("phase2a")

    assert result["filtered_results"] == []
    coverage = result["retrieval_coverage"]
    assert coverage["status"] == "partial"
    assert "child_failed" in coverage["partial_reasons"]
    assert coverage["next_offset"] is None


# Slice 6: compat projections derive from project_legacy_from_coverage (R6)


def test_compat_projections_derive_from_coverage_authority_windowed() -> None:
    """Windowed partial: has_more means exactly next_offset is not None."""
    child = _phase2a_child(_phase2a_items(20))
    with patch(
        "tools.search_journals.orchestrator._get_search_fn",
        return_value=lambda **kwargs: child,
    ):
        result = SmartSearchOrchestrator().search("phase2a", include_evidence=True)

    coverage = result["retrieval_coverage"]
    assert coverage["status"] == "partial"
    assert coverage["next_offset"] == 15
    pack = result["evidence_pack"]
    assert pack["has_more"] is True
    assert pack["total_available"] == coverage["observed_total"] == 20
    assert len(pack["items"]) == coverage["returned"] == 15


def test_complete_coverage_keeps_compat_has_more_false_everywhere() -> None:
    child = _phase2a_child(_phase2a_items(3))
    with patch(
        "tools.search_journals.orchestrator._get_search_fn",
        return_value=lambda **kwargs: child,
    ):
        result = SmartSearchOrchestrator().search("phase2a", include_evidence=True)

    coverage = result["retrieval_coverage"]
    assert coverage["status"] == "complete"
    assert result["evidence_pack"]["has_more"] is False
    assert result["evidence_pack"]["total_available"] == 3


def test_uncontinuable_partial_has_truthfully_false_has_more() -> None:
    """child_failed partial: next_offset null, has_more false, still partial.

    Revision 4: has_more only signals a mechanical next page. An uncontinuable
    partial keeps has_more=false; completeness remains governed only by
    retrieval_coverage.status / partial_reasons, and the raw envelope's legacy
    totals are projected from the same coverage object.
    """
    failure = {
        "success": False,
        "error": {"code": "search_failed", "message": "synthetic failure"},
        "merged_results": [],
        "total_available": 0,
        "has_more": False,
        "performance": {"total_time_ms": 1.0},
    }

    with patch(
        "tools.search_journals.orchestrator._get_search_fn",
        return_value=lambda **kwargs: failure,
    ):
        result = SmartSearchOrchestrator().search("combined", include_evidence=True)

    coverage = result["retrieval_coverage"]
    assert coverage["status"] == "partial"
    assert "child_failed" in coverage["partial_reasons"]
    assert coverage["next_offset"] is None
    pack = result["evidence_pack"]
    assert pack["items"] == []
    assert pack["total_available"] == 0
    assert pack["has_more"] is False
    warnings = pack["query_context"]["warnings"]
    assert any(warning.startswith("subquery_failed:") for warning in warnings)


def test_raw_envelope_legacy_fields_are_projected_from_coverage() -> None:
    """total_matches/total_available/total_found/has_more mirror the coverage.

    A windowed partial projects exactly ``observed_total / observed_total /
    returned / next_offset is not None`` — never a status-derived has_more.
    """
    child = _phase2a_child(_phase2a_items(20))
    with patch(
        "tools.search_journals.orchestrator._get_search_fn",
        return_value=lambda **kwargs: child,
    ):
        single = SmartSearchOrchestrator().execute_search({"query": "phase2a"})

    coverage = single["retrieval_coverage"]
    raw = single["raw_results"]
    assert raw["total_matches"] == coverage["observed_total"] == 20
    assert raw["total_available"] == coverage["observed_total"] == 20
    assert raw["total_found"] == coverage["returned"] == 15
    assert raw["has_more"] is (coverage["next_offset"] is not None) is True


def test_final_page_projection_has_false_has_more_but_stays_partial() -> None:
    child = _phase2a_child(_phase2a_items(20))
    with patch(
        "tools.search_journals.orchestrator._get_search_fn",
        return_value=lambda **kwargs: child,
    ):
        result = SmartSearchOrchestrator().search("phase2a", include_evidence=True, offset=15)

    coverage = result["retrieval_coverage"]
    assert coverage["status"] == "partial"
    assert coverage["next_offset"] is None
    pack = result["evidence_pack"]
    assert pack["has_more"] is False
    assert pack["total_available"] == 20
    assert len(pack["items"]) == 5


# Legacy compatibility inputs degrade conservatively (design constraint)


def test_legacy_child_without_coverage_degrades_conservatively_to_partial() -> None:
    """Old callers/mocks without retrieval_coverage never yield complete.

    Revision 4 closed vocabulary: a missing/invalid child coverage authority
    fails closed for completeness via the existing ``child_failed`` reason —
    no invented reason is published — plus a safe warning without user query
    content. Legacy ``has_more`` / ``total_*`` projections are compatibility
    inputs only and can never prove completeness.
    """
    legacy = {
        "success": True,
        "query_params": {"query": "legacy"},
        "merged_results": _phase2a_items(3),
        "semantic_results": [],
        "total_available": 3,
        "has_more": False,
        "performance": {"total_time_ms": 1.0},
    }
    with patch(
        "tools.search_journals.orchestrator._get_search_fn",
        return_value=lambda **kwargs: legacy,
    ):
        result = SmartSearchOrchestrator().search("phase2a")

    coverage = result["retrieval_coverage"]
    assert _is_coverage_object(coverage)
    assert coverage["status"] == "partial"
    assert "child_failed" in coverage["partial_reasons"]
    assert all(
        reason
        in {
            "unread_page",
            "source_cap",
            "threshold_excluded",
            "child_failed",
            "index_not_fresh",
        }
        for reason in coverage["partial_reasons"]
    ), f"non-closed-vocabulary reason emitted: {coverage['partial_reasons']}"
    assert coverage["observed_total"] == 3
    # Revision 4: the partial has no executable continuation, so has_more is
    # truthfully false — completeness is governed only by status/reasons.
    assert coverage["next_offset"] is None


def test_missing_authority_fails_closed_via_child_failed_with_safe_warning() -> None:
    """A child without a valid coverage authority never proves complete.

    Single-query variant: legacy projections look complete (totals equal the
    item count, has_more false), yet the response must be partial with the
    closed-vocabulary ``child_failed`` reason and a safe warning that carries
    no user query or journal content.
    """
    legacy = {
        "success": True,
        "query_params": {"query": "legacy"},
        "merged_results": _phase2a_items(3),
        "semantic_results": [],
        "total_available": 3,
        "has_more": False,
        "performance": {"total_time_ms": 1.0},
        "warnings": [],
    }
    with patch(
        "tools.search_journals.orchestrator._get_search_fn",
        return_value=lambda **kwargs: legacy,
    ):
        result = SmartSearchOrchestrator().search("phase2a", include_evidence=True)

    coverage = result["retrieval_coverage"]
    assert coverage["status"] == "partial"
    assert "child_failed" in coverage["partial_reasons"]
    assert "coverage_authority_missing" not in coverage["partial_reasons"]
    warnings = result["evidence_pack"]["query_context"]["warnings"]
    missing_warnings = [
        warning for warning in warnings if warning.startswith("subquery_coverage_missing:")
    ]
    assert missing_warnings, "missing safe subquery_coverage_missing warning"
    assert all("legacy" not in warning for warning in missing_warnings)


def test_invalid_authority_fails_closed_via_child_failed() -> None:
    """A malformed coverage object is not an authority and fails closed too."""
    bogus = {
        "success": True,
        "query_params": {"query": "bogus"},
        "merged_results": _phase2a_items(2),
        "semantic_results": [],
        "total_available": 2,
        "has_more": False,
        "performance": {"total_time_ms": 1.0},
        "retrieval_coverage": {"schema_version": "retrieval_coverage.v9", "status": "complete"},
    }
    with patch(
        "tools.search_journals.orchestrator._get_search_fn",
        return_value=lambda **kwargs: bogus,
    ):
        result = SmartSearchOrchestrator().search("phase2a")

    coverage = result["retrieval_coverage"]
    assert coverage["schema_version"] == "retrieval_coverage.v1"
    assert coverage["status"] == "partial"
    assert "child_failed" in coverage["partial_reasons"]


def test_reason_child_failed_is_centralized_in_coverage_module() -> None:
    """The fifth closed reason lives in coverage.py, not the orchestrator."""
    import tools.search_journals.coverage as coverage_module
    import tools.search_journals.orchestrator as orchestrator_module

    assert coverage_module.REASON_CHILD_FAILED == "child_failed"
    assert orchestrator_module.REASON_CHILD_FAILED is coverage_module.REASON_CHILD_FAILED
    assert not hasattr(orchestrator_module, "REASON_COVERAGE_AUTHORITY_MISSING")


def test_legacy_child_has_more_forces_partial_coverage() -> None:
    legacy = {
        "success": True,
        "query_params": {"query": "legacy"},
        "merged_results": _phase2a_items(3),
        "semantic_results": [],
        "total_available": 50,
        "has_more": True,
        "performance": {"total_time_ms": 1.0},
    }
    with patch(
        "tools.search_journals.orchestrator._get_search_fn",
        return_value=lambda **kwargs: legacy,
    ):
        result = SmartSearchOrchestrator().search("phase2a")

    coverage = result["retrieval_coverage"]
    assert coverage["status"] == "partial"
    assert "unread_page" in coverage["partial_reasons"]


def test_negative_offset_is_rejected_by_public_entry() -> None:
    with pytest.raises(ValueError):
        SmartSearchOrchestrator().search("phase2a", offset=-1)


# Revision 4 correction: deterministic equal-score ordering + causal
# rank-tie continuation (repeat execution and page boundaries).


# Revision 4 correction: strongly-typed child coverage authority validation.
# An authority object must satisfy the full public retrieval_coverage.v1
# contract — required fields with documented types (int excludes bool,
# nonnegative counts/offset), the closed five-reason vocabulary, string
# limits, and a status consistent with the completeness invariant. Anything
# else is not an authority and must fail closed via child_failed.


def _valid_coverage_dict() -> dict[str, Any]:
    """A minimal well-formed authority object (production builder output)."""
    return build_retrieval_coverage(observed_total=1, returned=1)


def _mutated(
    base: dict[str, Any], *, pop: tuple[str, ...] = (), **overrides: Any
) -> dict[str, Any]:
    obj = dict(base)
    for key in pop:
        obj.pop(key, None)
    obj.update(overrides)
    return obj


_INVALID_AUTHORITY_CASES: list[tuple[str, dict[str, Any]]] = [
    (
        "lead_exact_artifact_invented_reason_and_missing_fields",
        {
            "schema_version": "retrieval_coverage.v1",
            "status": "partial",
            "partial_reasons": ["invented_reason"],
            "observed_total": 1,
        },
    ),
    (
        # The Lead's exact false-complete artifact: a hand-made 'partial'
        # claim with no defect signal. Two-way iff: an object that proves
        # completeness must say 'complete'; saying 'partial' while proving
        # completeness is self-inconsistent and not an authority.
        "lead_exact_artifact_partial_claim_without_defect_signal",
        {
            "schema_version": "retrieval_coverage.v1",
            "status": "partial",
            "observed_total": 1,
            "returned": 1,
            "next_offset": None,
            "partial_reasons": [],
            "limits_applied": [],
        },
    ),
    (
        "returned_exceeds_observed_total",
        _mutated(
            _valid_coverage_dict(),
            observed_total=1,
            returned=3,
            status="partial",
        ),
    ),
    (
        "returned_exceeds_observed_total_complete_claim",
        _mutated(
            _valid_coverage_dict(),
            observed_total=1,
            returned=3,
            status="complete",
        ),
    ),
    (
        "missing_all_required_fields",
        {"schema_version": "retrieval_coverage.v1", "status": "partial"},
    ),
    ("missing_observed_total", _mutated(_valid_coverage_dict(), pop=("observed_total",))),
    ("missing_returned", _mutated(_valid_coverage_dict(), pop=("returned",))),
    ("missing_next_offset", _mutated(_valid_coverage_dict(), pop=("next_offset",))),
    ("missing_partial_reasons", _mutated(_valid_coverage_dict(), pop=("partial_reasons",))),
    ("missing_limits_applied", _mutated(_valid_coverage_dict(), pop=("limits_applied",))),
    ("bool_observed_total", _mutated(_valid_coverage_dict(), observed_total=True)),
    ("bool_returned", _mutated(_valid_coverage_dict(), returned=False)),
    ("negative_observed_total", _mutated(_valid_coverage_dict(), observed_total=-1)),
    ("negative_returned", _mutated(_valid_coverage_dict(), returned=-3)),
    ("string_observed_total", _mutated(_valid_coverage_dict(), observed_total="1")),
    ("float_returned", _mutated(_valid_coverage_dict(), returned=1.0)),
    ("bool_next_offset", _mutated(_valid_coverage_dict(), next_offset=True)),
    ("negative_next_offset", _mutated(_valid_coverage_dict(), next_offset=-5)),
    ("string_next_offset", _mutated(_valid_coverage_dict(), next_offset="15")),
    ("string_partial_reasons", _mutated(_valid_coverage_dict(), partial_reasons="unread_page")),
    ("dict_limits_applied", _mutated(_valid_coverage_dict(), limits_applied={"a": 1})),
    ("non_string_limit_entry", _mutated(_valid_coverage_dict(), limits_applied=[15])),
    (
        "unknown_partial_reason",
        _mutated(
            _valid_coverage_dict(),
            status="partial",
            partial_reasons=["invented_reason"],
        ),
    ),
    (
        "complete_but_returned_below_observed",
        _mutated(_valid_coverage_dict(), observed_total=5, returned=3, status="complete"),
    ),
    (
        "complete_but_next_offset_present",
        _mutated(
            _valid_coverage_dict(),
            next_offset=3,
            status="complete",
        ),
    ),
    (
        "complete_but_reasons_present",
        _mutated(
            _valid_coverage_dict(),
            status="complete",
            partial_reasons=["unread_page"],
        ),
    ),
    (
        "complete_but_limits_present",
        _mutated(
            _valid_coverage_dict(),
            status="complete",
            limits_applied=["result_limit:15"],
        ),
    ),
]


@pytest.mark.parametrize(
    ("label", "candidate"),
    _INVALID_AUTHORITY_CASES,
    ids=[label for label, _ in _INVALID_AUTHORITY_CASES],
)
def test_malformed_coverage_object_is_not_a_child_authority(
    label: str, candidate: dict[str, Any]
) -> None:
    """Each contract violation disqualifies the object as an authority."""
    from tools.search_journals.orchestrator import _is_authority_coverage

    assert (
        _is_authority_coverage(candidate) is False
    ), f"malformed coverage object accepted as authority: {label}"


@pytest.mark.parametrize(
    "candidate",
    [
        build_retrieval_coverage(observed_total=4, returned=4),
        build_retrieval_coverage(observed_total=20, returned=15),
        build_retrieval_coverage(
            observed_total=4,
            returned=4,
            partial_reasons=["threshold_excluded"],
            limits_applied=["fts_threshold:0.35"],
        ),
        build_retrieval_coverage(
            observed_total=20,
            returned=15,
            partial_reasons=["child_failed", "unread_page"],
            limits_applied=["result_limit:15"],
        ),
        build_retrieval_coverage(observed_total=0, returned=0),
    ],
)
def test_well_formed_coverage_objects_remain_valid_authorities(
    candidate: dict[str, Any],
) -> None:
    """Production-builder outputs (complete, partial, empty) stay valid."""
    from tools.search_journals.orchestrator import _is_authority_coverage

    assert _is_authority_coverage(candidate) is True


def test_invented_reason_never_propagates_from_malformed_authority() -> None:
    """The Lead's exact artifact: invented reason must not become authority.

    A schema_version/status-shaped object with missing required fields and an
    invented partial reason is NOT an authority: the child fails closed via
    ``child_failed`` (closed vocabulary), the invented reason never propagates,
    and the safe count-only warning is emitted.
    """
    bogus = {
        "success": True,
        "query_params": {"query": "bogus"},
        "merged_results": _phase2a_items(1),
        "semantic_results": [],
        "total_available": 1,
        "has_more": False,
        "performance": {"total_time_ms": 1.0},
        "warnings": [],
        "retrieval_coverage": {
            "schema_version": "retrieval_coverage.v1",
            "status": "partial",
            "partial_reasons": ["invented_reason"],
            "observed_total": 1,
        },
    }
    with patch(
        "tools.search_journals.orchestrator._get_search_fn",
        return_value=lambda **kwargs: bogus,
    ):
        result = SmartSearchOrchestrator().search("phase2a", include_evidence=True)

    coverage = result["retrieval_coverage"]
    assert coverage["schema_version"] == "retrieval_coverage.v1"
    assert coverage["status"] == "partial"
    assert "child_failed" in coverage["partial_reasons"]
    assert "invented_reason" not in coverage["partial_reasons"]
    assert all(
        reason
        in {"unread_page", "source_cap", "threshold_excluded", "child_failed", "index_not_fresh"}
        for reason in coverage["partial_reasons"]
    )
    assert coverage["next_offset"] is None
    warnings = result["evidence_pack"]["query_context"]["warnings"]
    missing_warnings = [
        warning for warning in warnings if warning.startswith("subquery_coverage_missing:")
    ]
    assert missing_warnings, "missing safe subquery_coverage_missing warning"
    assert all("bogus" not in warning and "phase2a" not in warning for warning in missing_warnings)


def test_inconsistent_complete_authority_fails_closed_via_child_failed() -> None:
    """A status='complete' claim with a remainder is not provable."""
    bogus = {
        "success": True,
        "query_params": {"query": "bogus"},
        "merged_results": _phase2a_items(3),
        "semantic_results": [],
        "total_available": 3,
        "has_more": False,
        "performance": {"total_time_ms": 1.0},
        "warnings": [],
        "retrieval_coverage": {
            "schema_version": "retrieval_coverage.v1",
            "status": "complete",
            "observed_total": 5,
            "returned": 3,
            "next_offset": None,
            "partial_reasons": [],
            "limits_applied": [],
        },
    }
    with patch(
        "tools.search_journals.orchestrator._get_search_fn",
        return_value=lambda **kwargs: bogus,
    ):
        result = SmartSearchOrchestrator().search("phase2a")

    coverage = result["retrieval_coverage"]
    assert coverage["status"] == "partial"
    assert "child_failed" in coverage["partial_reasons"]
    # Legacy compatibility fallback keeps the observed lower bound.
    assert coverage["observed_total"] == 3
    assert coverage["returned"] == 3
    assert coverage["next_offset"] is None


def test_partial_claim_without_defect_signal_never_rebuilds_complete() -> None:
    """The Lead's exact false-complete path must stay impossible.

    A child coverage object shaped as ``status='partial'`` with
    ``observed_total == returned``, ``next_offset=null`` and empty
    reasons/limits carries no defect signal: it is NOT an authority (the
    public contract's two-way iff says such an object must claim 'complete'),
    so the child fails closed via ``child_failed`` and the public parent
    coverage stays partial — it must never be rebuilt as a false complete.
    """
    bogus = {
        "success": True,
        "query_params": {"query": "bogus"},
        "merged_results": _phase2a_items(1),
        "semantic_results": [],
        "total_available": 1,
        "has_more": False,
        "performance": {"total_time_ms": 1.0},
        "warnings": [],
        "retrieval_coverage": {
            "schema_version": "retrieval_coverage.v1",
            "status": "partial",
            "observed_total": 1,
            "returned": 1,
            "next_offset": None,
            "partial_reasons": [],
            "limits_applied": [],
        },
    }
    with patch(
        "tools.search_journals.orchestrator._get_search_fn",
        return_value=lambda **kwargs: bogus,
    ):
        result = SmartSearchOrchestrator().search("phase2a", include_evidence=True)

    coverage = result["retrieval_coverage"]
    assert coverage["schema_version"] == "retrieval_coverage.v1"
    assert coverage["status"] == "partial", "false-complete rebuild of an invalid authority"
    assert "child_failed" in coverage["partial_reasons"]
    assert coverage["next_offset"] is None
    # Legacy projection stays truthful: no mechanical continuation.
    assert result["evidence_pack"]["has_more"] is False
    warnings = result["evidence_pack"]["query_context"]["warnings"]
    missing_warnings = [
        warning for warning in warnings if warning.startswith("subquery_coverage_missing:")
    ]
    assert missing_warnings, "missing safe subquery_coverage_missing warning"
