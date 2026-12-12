#!/usr/bin/env python3
"""Tests for QuerySpec typed loader (R2-B2).

Covers:
  1. All queries from real golden_queries.yaml convert to QuerySpec
  2. Non-overlay query round-trip (semantic equality)
  3. Synthetic overlay query_override case
  4. expected_titles_add / must_contain_title_override post-overlay dict
  5. broad_eval query preserves mode/predicate
  6. Unknown future fields preserved
  7. Dependency direction: eval_query_specs never imports run_eval, and
     run_eval._build_ir_eval_section imports eval_query_specs explicitly
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from tools.eval.private_data import get_golden_queries_path
from tools.eval.eval_query_specs import dicts_to_query_specs, load_query_specs
from tools.eval.eval_serialization import assert_semantic_equal
from tools.eval.eval_types import QuerySpec

GOLDEN_QUERIES_PATH = get_golden_queries_path()
pytestmark = pytest.mark.skipif(
    not GOLDEN_QUERIES_PATH.exists(),
    reason="local/private eval query set not present in public checkout",
)


def _load_raw_queries() -> list[dict]:
    payload = yaml.safe_load(GOLDEN_QUERIES_PATH.read_text(encoding="utf-8"))
    return payload.get("queries", []) if isinstance(payload, dict) else []


# ---------------------------------------------------------------------------
# 1. All queries from real golden_queries.yaml convert to QuerySpec
# ---------------------------------------------------------------------------


class TestRealYamlConversion:
    """Every query in the real YAML must convert without error."""

    def test_all_queries_convert(self) -> None:
        specs = load_query_specs()
        raw = _load_raw_queries()
        assert len(specs) == len(raw)

    def test_query_ids_populated(self) -> None:
        specs = load_query_specs()
        for spec in specs:
            assert spec.query_id, f"Empty query_id in {spec}"
            assert spec.query, f"Empty query in {spec}"
            assert spec.category, f"Empty category in {spec}"

    def test_expected_min_results_valid(self) -> None:
        specs = load_query_specs()
        for spec in specs:
            assert spec.expected_min_results >= 0


# ---------------------------------------------------------------------------
# 2. Non-overlay query round-trip
# ---------------------------------------------------------------------------


class TestNonOverlayRoundTrip:
    """QuerySpec.to_dict() must be semantically equal to the original dict."""

    def test_first_query_roundtrip(self) -> None:
        raw = _load_raw_queries()
        # GQ07 — simple non-overlay query
        q = next(q for q in raw if q.get("id") == "GQ07")
        spec = QuerySpec.from_dict(q)
        assert_semantic_equal(q, spec.to_dict())

    def test_broad_eval_query_roundtrip(self) -> None:
        raw = _load_raw_queries()
        # GQ52 — has broad_eval
        q = next(q for q in raw if q.get("id") == "GQ52")
        spec = QuerySpec.from_dict(q)
        assert_semantic_equal(q, spec.to_dict())

    def test_skip_until_phase_roundtrip(self) -> None:
        raw = _load_raw_queries()
        q = next(q for q in raw if q.get("id") == "GQ20")
        spec = QuerySpec.from_dict(q)
        assert_semantic_equal(q, spec.to_dict())
        assert spec.skip_until_phase == 3

    def test_audit_note_string_roundtrip(self) -> None:
        raw = _load_raw_queries()
        q = next(q for q in raw if q.get("id") == "GQ53")
        spec = QuerySpec.from_dict(q)
        assert_semantic_equal(q, spec.to_dict())
        assert isinstance(spec.audit_note, str)

    def test_audit_note_list_roundtrip(self) -> None:
        raw = _load_raw_queries()
        q = next(q for q in raw if q.get("id") == "GQ52")
        spec = QuerySpec.from_dict(q)
        assert isinstance(spec.audit_note, list)

    def test_empty_must_contain_title_roundtrip(self) -> None:
        raw = _load_raw_queries()
        # GQ128 has must_contain_title: []
        q = next(q for q in raw if q.get("id") == "GQ128")
        spec = QuerySpec.from_dict(q)
        rt = spec.to_dict()
        assert rt["expected"]["must_contain_title"] == []
        assert_semantic_equal(q, rt)

    def test_no_must_contain_title_roundtrip(self) -> None:
        raw = _load_raw_queries()
        # GQ09 has no must_contain_title
        q = next(q for q in raw if q.get("id") == "GQ09")
        spec = QuerySpec.from_dict(q)
        rt = spec.to_dict()
        assert "must_contain_title" not in rt["expected"]
        assert_semantic_equal(q, rt)

    def test_all_queries_roundtrip(self) -> None:
        """Every query in the YAML must round-trip."""
        raw = _load_raw_queries()
        for q in raw:
            spec = QuerySpec.from_dict(q)
            assert_semantic_equal(q, spec.to_dict())


# ---------------------------------------------------------------------------
# 3. Synthetic overlay query_override case
# ---------------------------------------------------------------------------


class TestOverlayQueryOverride:
    """Post-overlay dict with query_override."""

    def _make_overlay_dict(self) -> dict:
        return {
            "id": "GQ07",
            "query": "private override query",
            "category": "entity_expansion",
            "description": "Rare alias should still find the parent-child journal",
            "expected": {
                "min_results": 1,
                "must_contain_title": ["回忆小风筝"],
            },
            "tags": ["entity", "alias", "expansion"],
            "_public_query": "小风筝",
        }

    def test_overlay_fields(self) -> None:
        spec = QuerySpec.from_dict(self._make_overlay_dict())
        assert spec.query == "private override query"
        assert spec.public_query == "小风筝"
        assert spec.overlay_applied is True

    def test_overlay_roundtrip(self) -> None:
        original = self._make_overlay_dict()
        spec = QuerySpec.from_dict(original)
        rt = spec.to_dict()
        assert rt["query"] == "private override query"
        assert rt["_public_query"] == "小风筝"
        assert_semantic_equal(original, rt)

    def test_overlay_via_applied_query_ids(self) -> None:
        data = {
            "id": "GQ09",
            "query": "人生碎片",
            "category": "edge_case",
            "description": "test",
            "expected": {"min_results": 1},
            "tags": ["test"],
        }
        spec = QuerySpec.from_dict(data, applied_query_ids={"GQ09"})
        assert spec.overlay_applied is True
        # overlay_applied should NOT appear in to_dict
        rt = spec.to_dict()
        assert "overlay_applied" not in rt

    def test_non_overlay_via_applied_query_ids(self) -> None:
        data = {
            "id": "GQ09",
            "query": "人生碎片",
            "category": "edge_case",
            "description": "test",
            "expected": {"min_results": 1},
            "tags": ["test"],
        }
        spec = QuerySpec.from_dict(data, applied_query_ids=set())
        assert spec.overlay_applied is False


# ---------------------------------------------------------------------------
# 4. expected_titles_add / must_contain_title_override post-overlay dict
# ---------------------------------------------------------------------------


class TestOverlayTitleModifications:
    """Post-overlay dicts with modified expected.must_contain_title."""

    def test_must_contain_title_override(self) -> None:
        """Overlay replaced the entire must_contain_title list."""
        data = {
            "id": "GQ25",
            "query": "我的女儿",
            "category": "entity_expansion",
            "description": "test",
            "expected": {
                "min_results": 3,
                "must_contain_title": ["关于晴岚的事", "回忆小风筝"],
            },
            "tags": ["test"],
        }
        spec = QuerySpec.from_dict(data)
        assert spec.expected_must_contain_title == ["关于晴岚的事", "回忆小风筝"]
        assert_semantic_equal(data, spec.to_dict())

    def test_expected_titles_add(self) -> None:
        """Overlay extended the must_contain_title list."""
        data = {
            "id": "GQ25",
            "query": "我的女儿",
            "category": "entity_expansion",
            "description": "test",
            "expected": {
                "min_results": 3,
                "must_contain_title": [
                    "回忆小风筝",
                    "关于晴岚的事",
                    "晴岚最爱的玩具陪我继续睡觉",
                    "new title from overlay",
                ],
            },
            "tags": ["test"],
        }
        spec = QuerySpec.from_dict(data)
        assert len(spec.expected_must_contain_title) == 4
        assert "new title from overlay" in spec.expected_must_contain_title
        assert_semantic_equal(data, spec.to_dict())


# ---------------------------------------------------------------------------
# 5. broad_eval query preserves mode/predicate
# ---------------------------------------------------------------------------


class TestBroadEvalPreservation:
    """broad_eval dict must survive round-trip intact."""

    def test_broad_eval_season(self) -> None:
        raw = _load_raw_queries()
        q = next(q for q in raw if q.get("id") == "GQ52")
        spec = QuerySpec.from_dict(q)
        assert spec.broad_eval is not None
        assert spec.broad_eval["mode"] == "predicate_precision"
        assert spec.broad_eval["predicate"]["type"] == "season"

    def test_broad_eval_date_range(self) -> None:
        raw = _load_raw_queries()
        q = next(q for q in raw if q.get("id") == "GQ086")
        spec = QuerySpec.from_dict(q)
        assert spec.broad_eval is not None
        pred = spec.broad_eval["predicate"]
        assert pred["type"] == "date_range"
        assert pred["date_range"]["since"] == "2026-01-01"

    def test_broad_eval_date_topic(self) -> None:
        raw = _load_raw_queries()
        q = next(q for q in raw if q.get("id") == "GQ099")
        spec = QuerySpec.from_dict(q)
        assert spec.broad_eval is not None
        pred = spec.broad_eval["predicate"]
        assert pred["type"] == "date_topic"
        assert "think" in pred["topic_hints"]


# ---------------------------------------------------------------------------
# 6. Unknown future fields preserved
# ---------------------------------------------------------------------------


class TestUnknownFieldPreservation:
    """Unknown top-level and expected-sub fields must survive round-trip."""

    def test_top_level_unknown_field(self) -> None:
        data = {
            "id": "GQ-TEST",
            "query": "test",
            "category": "test",
            "description": "test",
            "expected": {"min_results": 0},
            "tags": ["test"],
            "future_priority": 5,
            "future_metadata": {"source": "auto"},
        }
        spec = QuerySpec.from_dict(data)
        assert_semantic_equal(data, spec.to_dict())

    def test_expected_unknown_field(self) -> None:
        data = {
            "id": "GQ-TEST",
            "query": "test",
            "category": "test",
            "description": "test",
            "expected": {
                "min_results": 1,
                "future_threshold": 0.8,
            },
            "tags": ["test"],
        }
        spec = QuerySpec.from_dict(data)
        rt = spec.to_dict()
        assert rt["expected"]["future_threshold"] == 0.8
        assert_semantic_equal(data, rt)

    def test_local_notes_preserved(self) -> None:
        data = {
            "id": "GQ07",
            "query": "小风筝",
            "category": "entity_expansion",
            "description": "test",
            "expected": {"min_results": 1},
            "tags": ["test"],
            "_local_notes": ["private note from overlay"],
        }
        spec = QuerySpec.from_dict(data)
        rt = spec.to_dict()
        assert rt["_local_notes"] == ["private note from overlay"]


# ---------------------------------------------------------------------------
# 7. Dependency direction / runtime integration check
# ---------------------------------------------------------------------------


class TestEvalQuerySpecsDependencyDirection:
    """Dependency-direction and runtime contract between run_eval and
    eval_query_specs.

    - ``eval_query_specs`` must not import ``run_eval`` (no reverse cycle:
      run_eval is the consumer, eval_query_specs is the typed loader).
    - ``run_eval._build_ir_eval_section`` must import ``eval_query_specs``
      explicitly (no string-obfuscated dynamic import) and execute cleanly.
    """

    @staticmethod
    def _collected_imports(module_path: Path) -> set[str]:
        import ast

        tree = ast.parse(module_path.read_text(encoding="utf-8"))
        imports: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports.add(node.module)
        return imports

    def test_eval_query_specs_does_not_import_run_eval(self) -> None:
        import tools.eval.eval_query_specs as eval_query_specs

        imports = self._collected_imports(Path(eval_query_specs.__file__))
        reverse = {name for name in imports if name == "tools.eval.run_eval"}
        assert not reverse, f"eval_query_specs must not import run_eval: found {reverse}"

    def test_run_eval_build_ir_eval_section_imports_specs_explicitly(self) -> None:
        import inspect

        import tools.eval.run_eval as run_eval

        func_source = inspect.getsource(run_eval._build_ir_eval_section)
        assert (
            "from tools.eval.eval_query_specs import" in func_source
        ), "_build_ir_eval_section must import eval_query_specs explicitly"
        assert (
            "importlib" not in func_source
        ), "_build_ir_eval_section must not load eval_query_specs via dynamic importlib"
        assert "__import__" not in func_source

    def test_run_eval_build_ir_eval_section_executes_cleanly(self) -> None:
        from tools.eval.eval_doc_catalog import DocRecord, make_doc_id_from_route
        from tools.eval.run_eval import _build_ir_eval_section

        route = "Journals/2026/01/2026-01-01.md"
        doc_id = make_doc_id_from_route(route)
        queries = [
            {
                "id": "IR-001",
                "query": "alpha",
                "category": "test",
                "description": "runtime check query",
                "expected": {"min_results": 1, "must_contain_title": ["Doc One"]},
            },
            {
                "id": "IR-002",
                "query": "nothing matches",
                "category": "test",
                "description": "negative query",
                "expected": {"min_results": 0},
            },
        ]
        catalog = [
            DocRecord(
                doc_id=doc_id,
                title="Doc One",
                date="2026-01-01",
                journal_route_path=route,
            )
        ]

        section = _build_ir_eval_section(
            queries=queries,
            per_query=[],
            doc_catalog=catalog,
            result_dict={},
        )

        assert section["artifacts"]["qrels"]["IR-001"] == {doc_id: 1}
        assert section["artifacts"]["qrels"]["IR-002"] == {}
        assert section["qrel_coverage"]["total_queries"] == 2
        assert section["qrel_coverage"]["resolved"] == 1
        assert section["qrel_coverage"]["negative"] == 1


# ---------------------------------------------------------------------------
# Unit tests for dicts_to_query_specs helper
# ---------------------------------------------------------------------------


class TestDictsToQuerySpecs:
    """dicts_to_query_specs converts a list of dicts correctly."""

    def test_empty_list(self) -> None:
        assert dicts_to_query_specs([]) == []

    def test_multiple_queries(self) -> None:
        data = [
            {
                "id": "Q1",
                "query": "a",
                "category": "test",
                "description": "test 1",
                "expected": {"min_results": 1},
                "tags": ["test"],
            },
            {
                "id": "Q2",
                "query": "b",
                "category": "test",
                "description": "test 2",
                "expected": {"min_results": 0},
                "tags": ["test"],
            },
        ]
        specs = dicts_to_query_specs(data)
        assert len(specs) == 2
        assert specs[0].query_id == "Q1"
        assert specs[1].query_id == "Q2"
