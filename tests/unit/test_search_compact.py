"""Unit tests for the pure compact search presentation projection.

``_project_compact_search_result`` is a final presentation step: it must
rebuild a slim single-array envelope without mutating its input and without
touching retrieval, ranking, pagination, or the fail-closed error envelope.
"""

from __future__ import annotations

import json
from copy import deepcopy
from typing import Any

from tools.search_journals.__main__ import _project_compact_search_result


def _merged_item(**overrides: Any) -> dict[str, Any]:
    item: dict[str, Any] = {
        "rel_path": "Journals/2026/05/life-index_2026-05-27_001.md",
        "title": "needle target",
        "display_label": "needle target",
        "date": "2026-05-27",
        "kind": "fragment",
        "entry_kind": "journal",
        "snippet": "<mark>needle</mark> here",
        "matched_in": "original",
        "search_rank": 1,
        "final_score": 117.0,
        "confidence": "medium",
        "path": "C:/abs/path/Journals/2026/05/life-index_2026-05-27_001.md",
        "journal_route_path": "2026/05/life-index_2026-05-27_001.md",
        "metadata": {"title": "needle target", "tags": []},
        "relevance": 70,
        "fts_score": 3.5,
        "rrf_score": 0.03,
        "source": "fts",
        "match_count": 1,
        "topic": ["work"],
        "related_entries": [],
        "backlinked_by": [],
    }
    item.update(overrides)
    return item


def _level3_envelope(**overrides: Any) -> dict[str, Any]:
    envelope: dict[str, Any] = {
        "success": True,
        "schema_version": "m16.search.v0",
        "query_params": {"query": "needle", "level": 3},
        "l1_results": [{"rel_path": "a.md"}],
        "l2_results": [{"rel_path": "b.md", "metadata": {"title": "b"}}],
        "l3_results": [{"rel_path": "c.md", "metadata": {"title": "c"}}],
        "semantic_results": [],
        "merged_results": [_merged_item()],
        "total_found": 1,
        "total_matches": 1,
        "total_available": 1,
        "has_more": False,
        "retrieval_coverage": {
            "schema_version": "retrieval_coverage.v1",
            "status": "complete",
            "observed_total": 1,
            "returned": 1,
            "next_offset": None,
            "partial_reasons": [],
            "limits_applied": [],
        },
        "warnings": [],
        "index_status": {"state": "fresh"},
        "no_confident_match": False,
        "entity_expansion": {"applied": False, "expansions": []},
        "entity_hints": [],
        "entity_graph_status": {"healthy": True},
        "performance": {"total_time_ms": 12.3},
        "provenance": {"generator": "search"},
        "search_plan": None,
        "ambiguity": {"has_ambiguity": False, "items": []},
        "hints": [],
        "semantic_note": "disabled",
        "semantic_available": False,
        "semantic_policy": "fallback",
        "semantic_fallback_used": False,
        "semantic_effective_policy": "off",
        "display_summary": "Showing 1 of 1 results",
        "_trace": {"steps": []},
        "events": [],
    }
    envelope.update(overrides)
    return envelope


def test_level3_compact_keeps_only_the_primary_single_array() -> None:
    compact = _project_compact_search_result(_level3_envelope())

    assert compact["compact"] is True
    assert compact["success"] is True
    assert set(compact) == {
        "success",
        "schema_version",
        "query_params",
        "total_found",
        "total_matches",
        "total_available",
        "has_more",
        "retrieval_coverage",
        "warnings",
        "index_status",
        "no_confident_match",
        "compact",
        "merged_results",
    }
    assert "l1_results" not in compact
    assert "l2_results" not in compact
    assert "l3_results" not in compact


def test_level3_compact_item_keeps_only_identity_and_ranking_fields() -> None:
    compact = _project_compact_search_result(_level3_envelope())

    (item,) = compact["merged_results"]
    assert item == {
        "rel_path": "Journals/2026/05/life-index_2026-05-27_001.md",
        "title": "needle target",
        "display_label": "needle target",
        "date": "2026-05-27",
        "kind": "fragment",
        "entry_kind": "journal",
        "snippet": "<mark>needle</mark> here",
        "matched_in": "original",
        "search_rank": 1,
        "final_score": 117.0,
        "confidence": "medium",
    }
    # The raw metadata blob, absolute path, and score breakdown never survive.
    assert "metadata" not in item
    assert "path" not in item
    assert "relevance" not in item
    assert "fts_score" not in item
    assert "rrf_score" not in item
    assert "provenance" not in item
    assert "performance" not in item
    assert "search_plan" not in item
    assert "ambiguity" not in item
    assert "_trace" not in item


def test_compact_item_drops_optional_fields_that_are_none() -> None:
    envelope = _level3_envelope(
        merged_results=[
            _merged_item(snippet=None),
            _merged_item(entry_kind=None, matched_in=None),
            _merged_item(search_rank=None, final_score=None, confidence=None),
        ]
    )

    compact = _project_compact_search_result(envelope)
    first, second, third = compact["merged_results"]

    # A None-valued optional field is dropped; the identity fields never move.
    base = {"rel_path", "title", "display_label", "date", "kind"}
    assert set(first) == base | {
        "entry_kind",
        "matched_in",
        "search_rank",
        "final_score",
        "confidence",
    }
    assert set(second) == base | {"snippet", "search_rank", "final_score", "confidence"}
    # ``matched_in`` stays only when the level window attached a real value.
    assert set(third) == base | {"entry_kind", "snippet", "matched_in"}


def test_level2_compact_keeps_only_l2_results() -> None:
    envelope = _level3_envelope(
        query_params={"topic": "work", "level": 2},
        merged_results=[],
        l2_results=[
            {
                "rel_path": "Journals/2026/05/life-index_2026-05-27_001.md",
                "title": "needle target",
                "display_label": "needle target",
                "date": "2026-05-27",
                "kind": "fragment",
                "entry_kind": "journal",
                "path": "C:/abs/path/entry.md",
                "journal_route_path": "2026/05/entry.md",
                "word_count": 6,
                "source": "metadata_cache",
                "metadata": {"title": "needle target", "tags": []},
            }
        ],
    )

    compact = _project_compact_search_result(envelope)

    assert set(compact) == {
        "success",
        "schema_version",
        "query_params",
        "total_found",
        "total_matches",
        "total_available",
        "has_more",
        "retrieval_coverage",
        "warnings",
        "index_status",
        "no_confident_match",
        "compact",
        "l2_results",
    }
    (item,) = compact["l2_results"]
    assert item == {
        "rel_path": "Journals/2026/05/life-index_2026-05-27_001.md",
        "title": "needle target",
        "display_label": "needle target",
        "date": "2026-05-27",
        "kind": "fragment",
        "entry_kind": "journal",
    }
    assert "metadata" not in item
    assert "word_count" not in item
    assert "journal_route_path" not in item


def test_level1_compact_keeps_only_l1_results() -> None:
    envelope = _level3_envelope(
        query_params={"topic": "work", "level": 1},
        merged_results=[],
        l2_results=[],
        l1_results=[
            {
                "rel_path": "Journals/2026/05/life-index_2026-05-27_001.md",
                "title": "needle target",
                "display_label": "needle target",
                "date": "2026-05-27",
                "kind": "fragment",
                "path": "C:/abs/path/entry.md",
                "source": "index:topic=work",
            }
        ],
        total_found=1,
        total_matches=1,
        total_available=1,
    )

    compact = _project_compact_search_result(envelope)

    assert "l1_results" in compact
    assert "l2_results" not in compact
    assert "merged_results" not in compact
    (item,) = compact["l1_results"]
    assert item == {
        "rel_path": "Journals/2026/05/life-index_2026-05-27_001.md",
        "title": "needle target",
        "display_label": "needle target",
        "date": "2026-05-27",
        "kind": "fragment",
    }


def test_missing_query_params_defaults_to_the_level3_primary_array() -> None:
    envelope = _level3_envelope()
    del envelope["query_params"]

    compact = _project_compact_search_result(envelope)

    assert "merged_results" in compact
    assert "l2_results" not in compact


def test_entity_expansion_kept_only_when_applied() -> None:
    applied = _project_compact_search_result(
        _level3_envelope(entity_expansion={"applied": True, "expansions": [{"term": "x"}]})
    )
    assert applied["entity_expansion"] == {"applied": True, "expansions": [{"term": "x"}]}

    not_applied = _project_compact_search_result(_level3_envelope())
    assert "entity_expansion" not in not_applied

    malformed = _project_compact_search_result(
        _level3_envelope(entity_expansion=["not", "a", "dict"])
    )
    assert "entity_expansion" not in malformed


def test_events_kept_only_when_non_empty() -> None:
    with_events = _project_compact_search_result(_level3_envelope(events=[{"type": "index_stale"}]))
    assert with_events["events"] == [{"type": "index_stale"}]

    empty = _project_compact_search_result(_level3_envelope())
    assert "events" not in empty


def test_absent_optional_envelope_keys_are_omitted() -> None:
    envelope = _level3_envelope()
    for key in ("schema_version", "total_found", "total_available", "index_status"):
        del envelope[key]

    compact = _project_compact_search_result(envelope)

    assert "schema_version" not in compact
    assert "total_found" not in compact
    assert "total_available" not in compact
    assert "index_status" not in compact
    assert compact["total_matches"] == 1
    assert compact["no_confident_match"] is False


def test_projection_is_pure_and_never_mutates_its_input() -> None:
    envelope = _level3_envelope()
    before = json.dumps(envelope, ensure_ascii=False, sort_keys=True)

    compact = _project_compact_search_result(envelope)

    assert json.dumps(envelope, ensure_ascii=False, sort_keys=True) == before
    assert compact is not envelope
    assert compact["merged_results"][0] is not envelope["merged_results"][0]
    # Mutating the projection never leaks back into the full envelope.
    compact["merged_results"][0]["title"] = "mutated"
    assert envelope["merged_results"][0]["title"] == "needle target"


def test_projection_output_is_json_serializable_and_stable() -> None:
    envelope = _level3_envelope()
    snapshot = deepcopy(envelope)

    first = json.dumps(_project_compact_search_result(envelope), ensure_ascii=False)
    second = json.dumps(_project_compact_search_result(snapshot), ensure_ascii=False)

    assert first == second
