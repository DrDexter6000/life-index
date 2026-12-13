#!/usr/bin/env python3
"""
Tests for Entity Runtime View — Round 7 Phase 1 Task 1.

Validates that build_runtime_view produces correct:
- by_lookup map (alias → entity, primary_name → entity, id → entity)
- reverse_relationships map (target_id → [(source_id, relation)])
- phrase_patterns list
- resolve_via_runtime lookup
"""

from pathlib import Path
from typing import Any

from tools.lib.entity_runtime import (
    _expand_related_entities,
    build_runtime_view,
    load_runtime_view,
    resolve_via_runtime,
)


def _generate_entities(n: int) -> list[dict[str, Any]]:
    """Generate n entities with aliases and relationships (correctness under load)."""
    entities = []
    for i in range(n):
        entities.append(
            {
                "id": f"entity_{i}",
                "type": "actor",
                "primary_name": f"人物{i}",
                "aliases": [f"P{i}", f"别名{i}"],
                "attributes": {},
                "relationships": [
                    {
                        "target": f"entity_{(i + 1) % n}",
                        "relation": "friend",
                    }
                ],
            }
        )
    return entities


def _sample_graph() -> list[dict]:
    return [
        {
            "id": "wife-001",
            "type": "actor",
            "primary_name": "王某某",
            "aliases": ["晴岚妈", "老婆"],
            "attributes": {},
            "relationships": [{"target": "author-self", "relation": "spouse_of"}],
        },
        {
            "id": "author-self",
            "type": "actor",
            "primary_name": "我",
            "aliases": [],
            "attributes": {},
            "relationships": [],
        },
        {
            "id": "mama",
            "type": "actor",
            "primary_name": "妈妈",
            "aliases": ["老妈", "婆婆"],
            "attributes": {},
            "relationships": [
                {"target": "author-self", "relation": "mother_of"},
                {"target": "tuantuan", "relation": "grandmother_of"},
            ],
        },
        {
            "id": "tuantuan",
            "type": "actor",
            "primary_name": "晴岚",
            "aliases": ["圆圆"],
            "attributes": {},
            "relationships": [{"target": "author-self", "relation": "child_of"}],
        },
        {
            "id": "chongqing",
            "type": "place",
            "primary_name": "重庆",
            "aliases": ["Chongqing", "山城", "老家"],
            "attributes": {},
            "relationships": [],
        },
    ]


class TestBuildRuntimeView:
    """Tests for build_runtime_view() producing correct derived structures."""

    def test_builds_lookup_by_alias(self) -> None:
        view = build_runtime_view(_sample_graph())

        assert view.by_lookup["老婆"]["id"] == "wife-001"
        assert view.by_lookup["晴岚妈"]["id"] == "wife-001"

    def test_builds_lookup_by_primary_name(self) -> None:
        view = build_runtime_view(_sample_graph())

        assert view.by_lookup["王某某"]["id"] == "wife-001"
        assert view.by_lookup["我"]["id"] == "author-self"
        assert view.by_lookup["妈妈"]["id"] == "mama"

    def test_builds_lookup_by_id(self) -> None:
        view = build_runtime_view(_sample_graph())

        assert view.by_lookup["wife-001"]["id"] == "wife-001"
        assert view.by_lookup["chongqing"]["id"] == "chongqing"

    def test_reverse_relationships_maps_target_to_sources(self) -> None:
        view = build_runtime_view(_sample_graph())

        # author-self is target of wife-001's spouse_of and mama's mother_of
        reverse = view.reverse_relationships["author-self"]
        source_ids = {pair[0] for pair in reverse}
        relations = {pair[1] for pair in reverse}

        assert "wife-001" in source_ids
        assert "mama" in source_ids
        assert "spouse_of" in relations
        assert "mother_of" in relations

    def test_reverse_relationships_single_source(self) -> None:
        view = build_runtime_view(_sample_graph())

        # tuantuan is target of mama's grandmother_of
        reverse = view.reverse_relationships["tuantuan"]
        assert len(reverse) == 1
        assert reverse[0] == ("mama", "grandmother_of")

    def test_reverse_relationships_empty_for_no_incoming(self) -> None:
        view = build_runtime_view(_sample_graph())

        # wife-001 has no incoming relationships
        assert view.reverse_relationships.get("wife-001", []) == []

    def test_runtime_view_reverse_lookup_correctness(self) -> None:
        """Verify reverse relationships are correct under load."""
        entities = _generate_entities(100)
        view = build_runtime_view(entities)

        # entity_0 has relationship to entity_1
        assert "entity_1" in view.reverse_relationships
        reverse = view.reverse_relationships["entity_1"]
        assert ("entity_0", "friend") in reverse

    def test_entities_stored(self) -> None:
        view = build_runtime_view(_sample_graph())

        assert len(view.entities) == 5
        ids = {e["id"] for e in view.entities}
        assert ids == {"wife-001", "author-self", "mama", "tuantuan", "chongqing"}

    def test_empty_graph_produces_empty_view(self) -> None:
        view = build_runtime_view([])

        assert view.entities == []
        assert view.by_lookup == {}
        assert view.reverse_relationships == {}

    def test_phrase_patterns_not_empty(self) -> None:
        view = build_runtime_view(_sample_graph())

        # Should have at least the default relationship phrase patterns
        assert len(view.phrase_patterns) > 0

    def test_phrase_patterns_use_grandparent_relations(self) -> None:
        view = build_runtime_view(_sample_graph())

        assert {pattern["suffix"]: pattern["relation"] for pattern in view.phrase_patterns}[
            "的奶奶"
        ] == "grandmother_of"
        assert {pattern["suffix"]: pattern["relation"] for pattern in view.phrase_patterns}[
            "的爷爷"
        ] == "grandfather_of"

    def test_phrase_patterns_include_child_suffixes(self) -> None:
        view = build_runtime_view(_sample_graph())

        relation_by_suffix = {
            pattern["suffix"]: pattern["relation"] for pattern in view.phrase_patterns
        }

        assert relation_by_suffix["的女儿"] == "child_of"
        assert relation_by_suffix["的儿子"] == "child_of"
        assert relation_by_suffix["的孩子"] == "child_of"

    def test_candidate_relationships_are_not_runtime_edges(self) -> None:
        graph = [
            {
                "id": "person-alice",
                "type": "actor",
                "primary_name": "Alice",
                "aliases": [],
                "relationships": [
                    {
                        "target": "person-bob",
                        "relation": "friend_of",
                        "status": "candidate",
                    }
                ],
            },
            {
                "id": "person-bob",
                "type": "actor",
                "primary_name": "Bob",
                "aliases": [],
                "relationships": [],
            },
        ]
        view = build_runtime_view(graph)
        alice = resolve_via_runtime("Alice", view)
        assert alice is not None

        related = _expand_related_entities(
            source=alice,
            relation="friend_of",
            view=view,
            direction="forward",
        )

        assert related == []


class TestResolveViaRuntime:
    """Tests for resolve_via_runtime() using the runtime view."""

    def test_resolve_by_alias(self) -> None:
        view = build_runtime_view(_sample_graph())

        result = resolve_via_runtime("老婆", view)

        assert result is not None
        assert result["id"] == "wife-001"

    def test_resolve_by_primary_name(self) -> None:
        view = build_runtime_view(_sample_graph())

        result = resolve_via_runtime("重庆", view)

        assert result is not None
        assert result["id"] == "chongqing"

    def test_resolve_by_id(self) -> None:
        view = build_runtime_view(_sample_graph())

        result = resolve_via_runtime("mama", view)

        assert result is not None
        assert result["primary_name"] == "妈妈"

    def test_resolve_not_found(self) -> None:
        view = build_runtime_view(_sample_graph())

        result = resolve_via_runtime("不存在的实体", view)

        assert result is None

    def test_resolve_on_empty_view(self) -> None:
        view = build_runtime_view([])

        result = resolve_via_runtime("anything", view)

        assert result is None


class TestCaseInsensitiveLookup:
    """resolve_via_runtime should resolve entities case-insensitively."""

    def test_alias_case_insensitive(self) -> None:
        view = build_runtime_view(_sample_graph())
        result = resolve_via_runtime("晴岚妈", view)
        assert result is not None
        assert result["id"] == "wife-001"

    def test_alias_uppercase_resolved_case_insensitive(self) -> None:
        view = build_runtime_view(_sample_graph())
        result = resolve_via_runtime("CHONGQING", view)
        assert result is not None
        assert result["id"] == "chongqing"

    def test_primary_name_mixed_case(self) -> None:
        view = build_runtime_view(_sample_graph())
        result = resolve_via_runtime("chongqing", view)
        assert result is not None
        assert result["id"] == "chongqing"

    def test_id_lookup_still_exact(self) -> None:
        view = build_runtime_view(_sample_graph())
        result = resolve_via_runtime("wife-001", view)
        assert result is not None
        assert result["id"] == "wife-001"

    def test_preserves_original_entity_payload(self) -> None:
        view = build_runtime_view(_sample_graph())
        result = resolve_via_runtime("CHONGQING", view)
        assert result["primary_name"] == "重庆"
        assert "Chongqing" in result["aliases"]


class TestLoadRuntimeView:
    """Tests for load_runtime_view() loading from YAML file."""

    def test_loads_from_yaml_file(self, tmp_path: Path) -> None:
        from tools.lib.entity_graph import save_entity_graph

        graph_path = tmp_path / "entity_graph.yaml"
        save_entity_graph(_sample_graph(), graph_path)

        view = load_runtime_view(graph_path)

        assert view.by_lookup["老婆"]["id"] == "wife-001"
        assert "author-self" in view.reverse_relationships

    def test_loads_empty_when_file_missing(self, tmp_path: Path) -> None:
        view = load_runtime_view(tmp_path / "nonexistent.yaml")

        assert view.entities == []
        assert view.by_lookup == {}
