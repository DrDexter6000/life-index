#!/usr/bin/env python3
"""
Tests for Search Expansion v2 — Round 7 Phase 1 Task 3.

Validates that the new phrase registry expands:
- Role labels (老婆, 妻子 → spouse entity's all names)
- Kinship phrase patterns (X的奶奶, X的妈妈, X的老婆)
- Place phrases (老家 → place entity expansion)
- Backward compatibility with existing alias expansion

R2-A1 expansion grammar fix tests:
- Single-character alias (渝) excluded from OR groups
- No recursive/nested OR from str.replace mutation
- Position-aware non-overlapping replacement
- Multi-character aliases (Chongqing, 山城) retained
- Parentheses balanced in expanded output
"""

from pathlib import Path


def _spouse_family_graph() -> list[dict]:
    """Entity graph with spouse + family relationships."""
    return [
        {
            "id": "wife-001",
            "type": "actor",
            "primary_name": "王某某",
            "aliases": ["晴岚妈", "老婆", "妻子"],
            "attributes": {},
            "relationships": [{"target": "author-self", "relation": "spouse_of"}],
        },
        {
            "id": "author-self",
            "type": "actor",
            "primary_name": "我",
            "aliases": [],
            "attributes": {},
            "relationships": [{"target": "wife-001", "relation": "spouse_of"}],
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


def _save_graph(entities: list[dict], isolated_data_dir: Path) -> None:
    from tools.lib.entity_graph import save_entity_graph

    save_entity_graph(entities, isolated_data_dir / "entity_graph.yaml")


class TestRoleLabelExpansion:
    """Role labels like 老婆 should expand to entity's full name group."""

    def test_wife_expands_to_all_names(self, isolated_data_dir: Path) -> None:
        from tools.search_journals.core import expand_query_with_entity_graph

        _save_graph(_spouse_family_graph(), isolated_data_dir)

        expanded = expand_query_with_entity_graph("老婆")

        assert "晴岚妈" in expanded
        assert "妻子" in expanded
        assert "王某某" in expanded

    def test_alias_expansion_still_works(self, isolated_data_dir: Path) -> None:
        """Backward compat: alias expansion via exact match still works."""
        from tools.search_journals.core import expand_query_with_entity_graph

        _save_graph(_spouse_family_graph(), isolated_data_dir)

        expanded = expand_query_with_entity_graph("婆婆")

        assert "妈妈" in expanded
        assert "老妈" in expanded


class TestRelationshipPhrasePatterns:
    """Phrase patterns like X的奶奶 should use the registry."""

    def test_granddaughter_of_grandma(self, isolated_data_dir: Path) -> None:
        """晴岚的奶奶 → expand mama entity names."""
        from tools.search_journals.core import expand_query_with_entity_graph

        _save_graph(_spouse_family_graph(), isolated_data_dir)

        expanded = expand_query_with_entity_graph("晴岚的奶奶")

        assert "妈妈" in expanded
        assert "婆婆" in expanded
        assert "老妈" in expanded

    def test_x_wife_phrase(self, isolated_data_dir: Path) -> None:
        """我的老婆 → expand wife entity names."""
        from tools.search_journals.core import expand_query_with_entity_graph

        _save_graph(_spouse_family_graph(), isolated_data_dir)

        expanded = expand_query_with_entity_graph("我的老婆")

        assert "王某某" in expanded
        assert "晴岚妈" in expanded

    def test_x_mother_phrase(self, isolated_data_dir: Path) -> None:
        """我的妈妈 → expand mama entity names."""
        from tools.search_journals.core import expand_query_with_entity_graph

        _save_graph(_spouse_family_graph(), isolated_data_dir)

        expanded = expand_query_with_entity_graph("我的妈妈")

        assert "老妈" in expanded
        assert "婆婆" in expanded

    def test_x_daughter_phrase(self, isolated_data_dir: Path) -> None:
        """我女儿 → expand child entity names via reverse relationship lookup."""
        from tools.search_journals.core import expand_query_with_entity_graph

        _save_graph(_spouse_family_graph(), isolated_data_dir)

        expanded = expand_query_with_entity_graph("我女儿")

        assert "晴岚" in expanded
        assert "圆圆" in expanded

    def test_x_child_phrase(self, isolated_data_dir: Path) -> None:
        """我的孩子 → expand child entity names via reverse relationship lookup."""
        from tools.search_journals.core import expand_query_with_entity_graph

        _save_graph(_spouse_family_graph(), isolated_data_dir)

        expanded = expand_query_with_entity_graph("我的孩子")

        assert "晴岚" in expanded
        assert "圆圆" in expanded

    def test_phrase_unknown_subject_passthrough(self, isolated_data_dir: Path) -> None:
        """X的老婆 where X is unknown → no crash, meaningful passthrough."""
        from tools.search_journals.core import expand_query_with_entity_graph

        _save_graph(_spouse_family_graph(), isolated_data_dir)

        expanded = expand_query_with_entity_graph("陌生人的老婆")

        # Should not crash; should still contain the query parts
        assert "陌生人" in expanded


class TestPlacePhraseExpansion:
    """Place-related phrases should expand correctly."""

    def test_hometown_expansion(self, isolated_data_dir: Path) -> None:
        """老家 should expand to hometown entity aliases."""
        from tools.search_journals.core import expand_query_with_entity_graph

        _save_graph(_spouse_family_graph(), isolated_data_dir)

        expanded = expand_query_with_entity_graph("老家的照片")

        assert "重庆" in expanded
        assert "山城" in expanded


class TestBackwardCompat:
    """Existing behavior must not regress."""

    def test_no_entity_match_passthrough(self, isolated_data_dir: Path) -> None:
        from tools.search_journals.core import expand_query_with_entity_graph

        expanded = expand_query_with_entity_graph("完全陌生的查询")

        assert expanded == "完全陌生的查询"

    def test_empty_graph_passthrough(self, isolated_data_dir: Path) -> None:
        from tools.search_journals.core import expand_query_with_entity_graph

        expanded = expand_query_with_entity_graph("任何查询")

        assert expanded == "任何查询"

    def test_project_alias_still_works(self, isolated_data_dir: Path) -> None:
        from tools.search_journals.core import expand_query_with_entity_graph

        graph = _spouse_family_graph() + [
            {
                "id": "life-index",
                "type": "project",
                "primary_name": "Life Index",
                "aliases": ["LobsterAI Journal", "日志系统"],
                "attributes": {},
                "relationships": [],
            }
        ]
        _save_graph(graph, isolated_data_dir)

        expanded = expand_query_with_entity_graph("LobsterAI Journal")

        assert "Life Index" in expanded
        assert "日志系统" in expanded


# ---------------------------------------------------------------------------
# R2-A1 Expansion Grammar Fix Tests
# ---------------------------------------------------------------------------


def _chongqing_with_short_alias_graph() -> list[dict]:
    """Entity graph matching production place-chongqing: includes 渝 alias."""
    return [
        {
            "id": "person-zhouyu",
            "type": "actor",
            "primary_name": "周渝",
            "aliases": [],
            "attributes": {},
            "relationships": [],
        },
        {
            "id": "place-chongqing",
            "type": "place",
            "primary_name": "重庆",
            "aliases": ["渝", "Chongqing", "山城"],
            "attributes": {},
            "relationships": [],
        },
    ]


def _count_substring(text: str, sub: str) -> int:
    return text.count(sub)


def _parentheses_balanced(text: str) -> bool:
    depth = 0
    for ch in text:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if depth < 0:
            return False
    return depth == 0


class TestExpansionGrammarFix:
    """R2-A1: position-aware replacement, no recursive expansion, short-alias filter."""

    def test_expansion_excludes_single_char_yu(self, isolated_data_dir: Path) -> None:
        """Single-character alias 渝 must NOT appear in the expanded query."""
        from tools.search_journals.core import expand_query_with_entity_graph

        _save_graph(_chongqing_with_short_alias_graph(), isolated_data_dir)
        expanded = expand_query_with_entity_graph("在重庆发生过的事")

        assert "渝" not in expanded

    def test_chongqing_appears_exactly_once(self, isolated_data_dir: Path) -> None:
        """Chongqing must appear exactly once (not recursively duplicated)."""
        from tools.search_journals.core import expand_query_with_entity_graph

        _save_graph(_chongqing_with_short_alias_graph(), isolated_data_dir)
        expanded = expand_query_with_entity_graph("在重庆发生过的事")

        assert _count_substring(expanded, "Chongqing") == 1

    def test_mountain_city_appears_exactly_once(self, isolated_data_dir: Path) -> None:
        """山城 must appear exactly once (not recursively duplicated)."""
        from tools.search_journals.core import expand_query_with_entity_graph

        _save_graph(_chongqing_with_short_alias_graph(), isolated_data_dir)
        expanded = expand_query_with_entity_graph("在重庆发生过的事")

        assert _count_substring(expanded, "山城") == 1

    def test_no_nested_or_groups(self, isolated_data_dir: Path) -> None:
        """Expanded query must not contain nested OR groups.

        A valid expansion looks like: 在(重庆 OR Chongqing OR 山城)发生过的事
        Nested would be: 在(重庆 OR (重庆 OR Chongqing) OR 山城)发生过的事
        """
        from tools.search_journals.core import expand_query_with_entity_graph

        _save_graph(_chongqing_with_short_alias_graph(), isolated_data_dir)
        expanded = expand_query_with_entity_graph("在重庆发生过的事")

        # Check: no "OR" appears inside an already-open parenthesis group
        # that itself contains "OR". Simpler: primary_name should appear
        # exactly once in the expanded query (not nested).
        assert _count_substring(expanded, "重庆") == 1

    def test_parentheses_balanced(self, isolated_data_dir: Path) -> None:
        """Parentheses in the expanded query must be balanced."""
        from tools.search_journals.core import expand_query_with_entity_graph

        _save_graph(_chongqing_with_short_alias_graph(), isolated_data_dir)
        expanded = expand_query_with_entity_graph("在重庆发生过的事")

        assert _parentheses_balanced(expanded)

    def test_embedded_or_group_has_explicit_fts_boundaries(self, isolated_data_dir: Path) -> None:
        """Embedded OR groups must have FTS5-valid AND separators, not glued.

        All expansion grammar properties verified in one focused test:
        - explicit AND boundaries around the OR group
        - single-char alias (渝) excluded
        - Chongqing and 山城 appear exactly once
        - no nested OR from recursive expansion
        - balanced parentheses
        """
        from tools.search_journals.core import expand_query_with_entity_graph

        _save_graph(_chongqing_with_short_alias_graph(), isolated_data_dir)
        expanded = expand_query_with_entity_graph("在重庆发生过的事")

        # Exact expected FTS5-valid form
        assert expanded == "在 AND (重庆 OR Chongqing OR 山城) AND 发生过的事"

        # Single-char alias excluded
        assert "渝" not in expanded

        # Multi-char aliases appear exactly once
        assert _count_substring(expanded, "Chongqing") == 1
        assert _count_substring(expanded, "山城") == 1

        # No nested OR (primary name appears once total)
        assert _count_substring(expanded, "重庆") == 1

        # Parentheses balanced
        assert _parentheses_balanced(expanded)

    def test_multi_char_aliases_retained(self, isolated_data_dir: Path) -> None:
        """Multi-character aliases Chongqing and 山城 must still be in OR group."""
        from tools.search_journals.core import expand_query_with_entity_graph

        _save_graph(_chongqing_with_short_alias_graph(), isolated_data_dir)
        expanded = expand_query_with_entity_graph("在重庆发生过的事")

        assert "Chongqing" in expanded
        assert "山城" in expanded
        assert "重庆" in expanded

    def test_surrounding_text_preserved(self, isolated_data_dir: Path) -> None:
        """Text around the matched entity must be preserved."""
        from tools.search_journals.core import expand_query_with_entity_graph

        _save_graph(_chongqing_with_short_alias_graph(), isolated_data_dir)
        expanded = expand_query_with_entity_graph("在重庆发生过的事")

        assert expanded.startswith("在")
        assert expanded.endswith("发生过的事")

    def test_primary_name_first_in_or_group(self, isolated_data_dir: Path) -> None:
        """Primary name 重庆 must be the first term in the OR group."""
        from tools.search_journals.core import expand_query_with_entity_graph

        _save_graph(_chongqing_with_short_alias_graph(), isolated_data_dir)
        expanded = expand_query_with_entity_graph("在重庆发生过的事")

        # Find the OR group and check 重庆 appears first
        or_group_start = expanded.index("(")
        or_group_end = expanded.index(")", or_group_start)
        or_content = expanded[or_group_start + 1 : or_group_end]
        terms = [t.strip() for t in or_content.split(" OR ")]
        assert terms[0] == "重庆"

    def test_overlapping_matches_longest_wins(self, isolated_data_dir: Path) -> None:
        """When two entity names overlap at the same position, longest wins."""
        from tools.search_journals.core import expand_query_with_entity_graph

        graph = _chongqing_with_short_alias_graph() + [
            {
                "id": "place-chongqing-city",
                "type": "place",
                "primary_name": "重庆城",
                "aliases": ["山城重庆"],
                "attributes": {},
                "relationships": [],
            },
        ]
        _save_graph(graph, isolated_data_dir)
        expanded = expand_query_with_entity_graph("在重庆城里散步")

        # Both 重庆 and 重庆城 match at position 1; longest (重庆城) should win
        assert "重庆城" in expanded

    def test_phrase_expansion_still_works_with_fix(self, isolated_data_dir: Path) -> None:
        """Family phrase patterns (我的老婆 etc.) must not regress."""
        from tools.search_journals.core import expand_query_with_entity_graph

        _save_graph(_spouse_family_graph(), isolated_data_dir)
        expanded = expand_query_with_entity_graph("我的老婆")

        assert "王某某" in expanded
        assert "晴岚妈" in expanded


# ---------------------------------------------------------------------------
# R2-A4 Path 2/3 Explicit AND Tests
# ---------------------------------------------------------------------------


class TestPath23ExplicitAnd:
    """R2-A4: Paths 2/3 must insert explicit AND around parenthesized OR groups.

    FTS5 rejects `(OR group) token` and `token (OR group)` adjacency —
    explicit AND is required at every parenthesized-group boundary.
    """

    def test_entity_token_with_following_plain_token(self, isolated_data_dir: Path) -> None:
        """Direct entity token + following plain token → explicit AND."""
        from tools.search_journals.core import expand_query_with_entity_graph

        _save_graph(_spouse_family_graph(), isolated_data_dir)
        expanded = expand_query_with_entity_graph("老婆 生日")

        assert "生日" in expanded
        # No implicit adjacency: `(group) 生日` is forbidden
        assert ") 生日" not in expanded
        # Must have explicit AND: `(group) AND 生日`
        assert ") AND 生日" in expanded

    def test_entity_token_with_leading_and_trailing_plain_tokens(
        self, isolated_data_dir: Path
    ) -> None:
        """Plain tokens on both sides of entity → AND before and after OR group."""
        from tools.search_journals.core import expand_query_with_entity_graph

        _save_graph(_spouse_family_graph(), isolated_data_dir)
        expanded = expand_query_with_entity_graph("买 老婆 礼物")

        assert "买" in expanded
        assert "礼物" in expanded
        # AND before OR group
        assert "买 AND (" in expanded
        # AND after OR group
        assert ") AND 礼物" in expanded
        # No implicit adjacency
        assert ") 礼物" not in expanded
        assert "买 (" not in expanded

    def test_phrase_expansion_with_surrounding_token(self, isolated_data_dir: Path) -> None:
        """Phrase-pattern expansion with leading plain token → explicit AND."""
        from tools.search_journals.core import expand_query_with_entity_graph

        _save_graph(_spouse_family_graph(), isolated_data_dir)
        expanded = expand_query_with_entity_graph("关于 我的老婆")

        assert "关于" in expanded
        # AND between plain token and OR group
        assert "关于 AND (" in expanded
        # No implicit adjacency
        assert "关于 (" not in expanded

    def test_path1_behavior_preserved(self, isolated_data_dir: Path) -> None:
        """Path 1 substring replacement output must not regress."""
        from tools.search_journals.core import expand_query_with_entity_graph

        _save_graph(_chongqing_with_short_alias_graph(), isolated_data_dir)
        expanded = expand_query_with_entity_graph("在重庆发生过的事")

        assert expanded == "在 AND (重庆 OR Chongqing OR 山城) AND 发生过的事"

    def test_single_entity_or_group_no_extra_and(self, isolated_data_dir: Path) -> None:
        """Single-token entity expansion stays as plain OR group, no leading/trailing AND."""
        from tools.search_journals.core import expand_query_with_entity_graph

        _save_graph(_spouse_family_graph(), isolated_data_dir)
        expanded = expand_query_with_entity_graph("老婆")

        assert expanded.startswith("(")
        assert expanded.endswith(")")
        assert "王某某" in expanded
        assert "AND" not in expanded


class TestCaseInsensitiveExpansion:
    """Entity expansion should work with different casing."""

    def test_case_insensitive_alias_expansion(self, isolated_data_dir: Path) -> None:
        from tools.search_journals.core import expand_query_with_entity_graph

        _save_graph(_spouse_family_graph(), isolated_data_dir)
        expanded = expand_query_with_entity_graph("chongqing")

        assert "重庆" in expanded

    def test_case_insensitive_primary_name_expansion(self, isolated_data_dir: Path) -> None:
        from tools.search_journals.core import expand_query_with_entity_graph

        _save_graph(_spouse_family_graph(), isolated_data_dir)
        expanded = expand_query_with_entity_graph("CHONGQING")

        assert "重庆" in expanded

    def test_case_insensitive_resolve_query_entities(self, isolated_data_dir: Path) -> None:
        from tools.search_journals.core import resolve_query_entities

        _save_graph(_spouse_family_graph(), isolated_data_dir)
        hints = resolve_query_entities("chongqing")

        assert len(hints) == 1
        assert hints[0]["entity_id"] == "chongqing"

    def test_ascii_short_alias_not_expanded_inside_word(self, isolated_data_dir: Path) -> None:
        from tools.search_journals.core import expand_query_with_entity_graph

        _save_graph(
            [
                {
                    "id": "life-index-project",
                    "type": "project",
                    "primary_name": "Life Index",
                    "aliases": ["LI"],
                    "attributes": {},
                    "relationships": [],
                },
                {
                    "id": "alice-person",
                    "type": "actor",
                    "primary_name": "Alice",
                    "aliases": ["Ali"],
                    "attributes": {},
                    "relationships": [],
                },
            ],
            isolated_data_dir,
        )

        assert expand_query_with_entity_graph("life") == "life"
        assert expand_query_with_entity_graph("Alibaba") == "Alibaba"
        assert expand_query_with_entity_graph("Align") == "Align"
        assert expand_query_with_entity_graph("Ali_note") == "Ali_note"

    def test_ascii_short_alias_expands_at_token_boundary(self, isolated_data_dir: Path) -> None:
        from tools.search_journals.core import expand_query_with_entity_graph

        _save_graph(
            [
                {
                    "id": "life-index-project",
                    "type": "project",
                    "primary_name": "Life Index",
                    "aliases": ["LI"],
                    "attributes": {},
                    "relationships": [],
                }
            ],
            isolated_data_dir,
        )

        expanded = expand_query_with_entity_graph("my LI project")

        assert '("Life Index" OR LI)' in expanded

    def test_case_insensitive_substring_expansion(self, isolated_data_dir: Path) -> None:
        from tools.search_journals.core import expand_query_with_entity_graph

        _save_graph(_spouse_family_graph(), isolated_data_dir)
        expanded = expand_query_with_entity_graph("在chongqing发生的事")

        assert "重庆" in expanded


# ---------------------------------------------------------------------------
# S1T Multi-Word Alias Hint Resolution Tests
# ---------------------------------------------------------------------------


def _life_index_project_graph() -> list[dict]:
    return [
        {
            "id": "life-index",
            "type": "project",
            "primary_name": "Life Index",
            "aliases": ["life index", "LobsterAI Journal", "日志系统"],
            "attributes": {},
            "relationships": [],
        },
        {
            "id": "life-index-project",
            "type": "project",
            "primary_name": "Life Index Project",
            "aliases": ["LIP"],
            "attributes": {},
            "relationships": [],
        },
    ]


class TestMultiWordAliasHintResolution:
    """S1T: compound multi-word queries must resolve entities whose primary
    name or alias spans multiple whitespace-separated tokens.
    """

    def test_resolve_query_entities_life_index_in_compound_query(
        self, isolated_data_dir: Path
    ) -> None:
        from tools.search_journals.core import resolve_query_entities

        _save_graph(_life_index_project_graph(), isolated_data_dir)
        hints = resolve_query_entities("life index graph search")

        assert len(hints) >= 1
        matched_ids = [h["entity_id"] for h in hints]
        assert "life-index" in matched_ids

    def test_resolve_query_entities_preserves_short_alias_boundary(
        self, isolated_data_dir: Path
    ) -> None:
        from tools.search_journals.core import resolve_query_entities

        _save_graph(
            _life_index_project_graph()
            + [
                {
                    "id": "alice-person",
                    "type": "actor",
                    "primary_name": "Alice",
                    "aliases": ["Ali"],
                    "attributes": {},
                    "relationships": [],
                },
            ],
            isolated_data_dir,
        )

        hints = resolve_query_entities("Align your Ali_note")

        assert not any(h["entity_id"] == "alice-person" for h in hints)

    def test_resolve_query_entities_multi_word_alias_primary_name(
        self, isolated_data_dir: Path
    ) -> None:
        from tools.search_journals.core import resolve_query_entities

        _save_graph(_life_index_project_graph(), isolated_data_dir)
        hints = resolve_query_entities("Life Index Project overview")

        assert any(h["entity_id"] == "life-index-project" for h in hints)

    def test_expand_query_multi_word_in_compound_query(self, isolated_data_dir: Path) -> None:
        from tools.search_journals.core import expand_query_with_entity_graph

        _save_graph(_life_index_project_graph(), isolated_data_dir)
        expanded = expand_query_with_entity_graph("life index graph search")

        assert "Life Index" in expanded
        assert "日志系统" in expanded


# ---------------------------------------------------------------------------
# T2: entity_hints_used in search_plan mirrors entity_hints
# ---------------------------------------------------------------------------


class TestEntityHintsUsedInSearchPlan:
    """T2-QP-SE: search_plan.entity_hints_used must mirror result.entity_hints."""

    def test_entity_hints_used_mirrors_entity_hints(self, isolated_data_dir: Path) -> None:
        from tools.search_journals.core import hierarchical_search

        _save_graph(_spouse_family_graph(), isolated_data_dir)
        result = hierarchical_search(query="老婆", level=3, semantic=False)
        entity_hints = result["entity_hints"]
        search_plan = result.get("search_plan")
        assert search_plan is not None, "search_plan should be populated for non-empty query"
        entity_hints_used = search_plan["entity_hints_used"]
        if entity_hints:
            assert entity_hints_used == entity_hints, (
                f"entity_hints_used should mirror entity_hints when hints resolved: "
                f"got {entity_hints_used}, expected {entity_hints}"
            )
        else:
            assert (
                entity_hints_used == []
            ), "entity_hints_used should be empty when no hints resolved"

    def test_entity_hints_used_empty_when_no_entity_match(self, isolated_data_dir: Path) -> None:
        from tools.search_journals.core import hierarchical_search

        _save_graph(_spouse_family_graph(), isolated_data_dir)
        result = hierarchical_search(query="完全陌生的查询xyz", level=3, semantic=False)
        search_plan = result.get("search_plan")
        assert search_plan is not None
        assert search_plan["entity_hints_used"] == []

    def test_entity_hints_used_mirrors_multi_entity_hints(self, isolated_data_dir: Path) -> None:
        from tools.search_journals.core import hierarchical_search

        _save_graph(_spouse_family_graph(), isolated_data_dir)
        result = hierarchical_search(query="老婆 重庆", level=3, semantic=False)
        entity_hints = result["entity_hints"]
        search_plan = result.get("search_plan")
        assert search_plan is not None
        if entity_hints:
            assert search_plan["entity_hints_used"] == entity_hints


# ---------------------------------------------------------------------------
# T6: Embedded CJK Entity Resolver Tests
# ---------------------------------------------------------------------------


def _chongqing_with_city_graph() -> list[dict]:
    """Graph with place-chongqing and place-chongqing-city for longest-match testing."""
    return [
        {
            "id": "person-zhouyu",
            "type": "actor",
            "primary_name": "周渝",
            "aliases": [],
            "attributes": {},
            "relationships": [],
        },
        {
            "id": "place-chongqing",
            "type": "place",
            "primary_name": "重庆",
            "aliases": ["渝", "Chongqing", "山城"],
            "attributes": {},
            "relationships": [],
        },
        {
            "id": "place-chongqing-city",
            "type": "place",
            "primary_name": "重庆城",
            "aliases": ["山城重庆"],
            "attributes": {},
            "relationships": [],
        },
    ]


class TestResolveQueryEntitiesEmbeddedCjk:
    """T6: resolve_query_entities must detect entity names embedded inside
    unsplit CJK tokens via substring scanning, mirroring the expander's
    _iter_entity_term_spans logic.
    """

    def test_resolve_embedded_chongqing(self, isolated_data_dir: Path) -> None:
        from tools.search_journals.core import resolve_query_entities

        _save_graph(_chongqing_with_short_alias_graph(), isolated_data_dir)
        hints = resolve_query_entities("在重庆发生过的事")

        assert len(hints) == 1
        assert hints[0]["entity_id"] == "place-chongqing"
        assert hints[0]["reason"] == "embedded_name_match"
        assert "重庆" in hints[0]["expansion_terms"]

    def test_resolve_embedded_chongqing_surrounded_longest_match(
        self, isolated_data_dir: Path
    ) -> None:
        from tools.search_journals.core import resolve_query_entities

        _save_graph(_chongqing_with_city_graph(), isolated_data_dir)
        hints = resolve_query_entities("在重庆城里散步")

        assert any(h["entity_id"] == "place-chongqing-city" for h in hints)

    def test_no_resolve_single_char_yu(self, isolated_data_dir: Path) -> None:
        from tools.search_journals.core import resolve_query_entities

        _save_graph(_chongqing_with_short_alias_graph(), isolated_data_dir)
        hints = resolve_query_entities("在重庆发生过的事")

        matched_ids = [h["entity_id"] for h in hints]
        assert "person-zhouyu" not in matched_ids

    def test_resolve_embedded_case_insensitive(self, isolated_data_dir: Path) -> None:
        from tools.search_journals.core import resolve_query_entities

        _save_graph(_chongqing_with_short_alias_graph(), isolated_data_dir)
        hints = resolve_query_entities("在chongqing发生的事")

        assert len(hints) == 1
        assert hints[0]["entity_id"] == "place-chongqing"
        assert hints[0]["reason"] == "embedded_name_match"

    def test_no_resolve_embedded_ascii_inside_word(self, isolated_data_dir: Path) -> None:
        from tools.search_journals.core import resolve_query_entities

        _save_graph(
            [
                {
                    "id": "alice-person",
                    "type": "actor",
                    "primary_name": "Alice",
                    "aliases": ["Ali"],
                    "attributes": {},
                    "relationships": [],
                },
            ],
            isolated_data_dir,
        )
        hints = resolve_query_entities("Alibaba")

        assert len(hints) == 0


# ---------------------------------------------------------------------------
# Safe FTS5 serialization, escaping and entity-expansion budgeting
# ---------------------------------------------------------------------------


def _special_alias_graph() -> list[dict]:
    return [
        {
            "id": "special-project",
            "type": "project",
            "primary_name": "Special Project",
            "aliases": [
                "multi word alias",
                "colon:alias",
                "star*alias",
                'quote"alias',
                "dash-alias",
                "dot.alias",
                "paren(alias)",
            ],
            "attributes": {},
            "relationships": [],
        }
    ]


def _many_alias_graph() -> list[dict]:
    return [
        {
            "id": "entity-one",
            "type": "project",
            "primary_name": "EntityOne",
            "aliases": [
                "One Alias One",
                "One Alias Two",
                "one-alias-three",
                "OneAliasFour",
                "OneAliasFive",
            ],
            "attributes": {},
            "relationships": [],
        },
        {
            "id": "entity-two",
            "type": "project",
            "primary_name": "EntityTwo",
            "aliases": [
                "Two Alias One",
                "Two Alias Two",
                "two-alias-three",
                "TwoAliasFour",
                "TwoAliasFive",
            ],
            "attributes": {},
            "relationships": [],
        },
        {
            "id": "entity-three",
            "type": "project",
            "primary_name": "EntityThree",
            "aliases": [
                "Three Alias One",
                "Three Alias Two",
                "three-alias-three",
                "ThreeAliasFour",
                "ThreeAliasFive",
            ],
            "attributes": {},
            "relationships": [],
        },
    ]


class TestSafeFtsSerialization:
    """Expanded entity terms must be valid FTS5 literals, never bare syntax."""

    def test_multi_word_aliases_stay_quoted_phrases(self, isolated_data_dir: Path) -> None:
        from tools.search_journals.core import expand_query_with_entity_graph

        _save_graph(_special_alias_graph(), isolated_data_dir)
        expanded = expand_query_with_entity_graph("Special Project")

        assert '("Special Project"' in expanded
        assert '"multi word alias"' in expanded
        assert '"paren(alias)"' in expanded
        assert _parentheses_balanced(expanded)
        # Multi-word terms must never be split into bare tokens.
        assert "(Special AND Project" not in expanded
        assert "multi AND word" not in expanded

    def test_special_character_aliases_are_safely_escaped(self, isolated_data_dir: Path) -> None:
        from tools.search_journals.core import expand_query_with_entity_graph

        _save_graph(_special_alias_graph(), isolated_data_dir)
        expanded = expand_query_with_entity_graph("Special Project")

        assert '"colon:alias"' in expanded
        assert '"star*alias"' in expanded
        assert '"quote""alias"' in expanded
        assert '"dash-alias"' in expanded
        assert '"dot.alias"' in expanded
        assert '"paren(alias)"' in expanded
        assert _parentheses_balanced(expanded)
        assert expanded.count('"') % 2 == 0

    def test_adjacent_clauses_and_keywords_use_explicit_and(self, isolated_data_dir: Path) -> None:
        from tools.search_journals.core import expand_query_with_entity_graph

        graph = [
            {
                "id": "alice",
                "type": "actor",
                "primary_name": "Alice",
                "aliases": ["Alicia"],
                "attributes": {},
                "relationships": [],
            },
            {
                "id": "beijing",
                "type": "place",
                "primary_name": "Beijing",
                "aliases": ["Peking"],
                "attributes": {},
                "relationships": [],
            },
        ]
        _save_graph(graph, isolated_data_dir)
        expanded = expand_query_with_entity_graph("Alice 生日 Beijing 2.0")

        assert "(Alice OR Alicia) AND 生日 AND (Beijing OR Peking) AND 2.0" == expanded
        assert _parentheses_balanced(expanded)
        assert ") 生日" not in expanded
        assert ") 2.0" not in expanded

    def test_caller_explicit_operators_are_preserved(self, isolated_data_dir: Path) -> None:
        from tools.search_journals.core import expand_query_with_entity_graph

        _save_graph(_spouse_family_graph(), isolated_data_dir)
        expanded_or = expand_query_with_entity_graph("老婆 OR 生日")
        expanded_and = expand_query_with_entity_graph("老婆 AND 生日")

        assert " OR 生日" in expanded_or
        assert " AND OR " not in expanded_or
        assert "OR AND" not in expanded_or
        assert _parentheses_balanced(expanded_or)
        assert ") AND 生日" in expanded_and
        assert _parentheses_balanced(expanded_and)


class TestEntityExpansionBudgeting:
    """Expanded FTS queries must fit token/char budgets without broken syntax."""

    def test_multi_entity_expansion_respects_token_budget(self, isolated_data_dir: Path) -> None:
        from tools.lib.fts_search import MAX_FTS_MATCH_QUERY_CHARS, MAX_FTS_MATCH_QUERY_TOKENS
        from tools.search_journals.core import expand_query_with_entity_graph

        _save_graph(_many_alias_graph(), isolated_data_dir)
        query = "EntityOne EntityTwo EntityThree keywordone keywordtwo"
        expanded = expand_query_with_entity_graph(query)

        assert len(expanded.split()) <= MAX_FTS_MATCH_QUERY_TOKENS
        assert len(expanded) <= MAX_FTS_MATCH_QUERY_CHARS
        assert _parentheses_balanced(expanded)
        for required in (
            "EntityOne",
            "EntityTwo",
            "EntityThree",
            "keywordone",
            "keywordtwo",
        ):
            assert required in expanded
        assert " AND AND " not in expanded
        assert not expanded.startswith(("AND ", "OR ", "NOT "))
        assert not expanded.endswith((" AND", " OR", " NOT"))

    def test_long_alias_expansion_respects_char_budget(self, isolated_data_dir: Path) -> None:
        from tools.lib.fts_search import MAX_FTS_MATCH_QUERY_CHARS, MAX_FTS_MATCH_QUERY_TOKENS
        from tools.search_journals.core import expand_query_with_entity_graph

        graph = [
            {
                "id": "long-budget",
                "type": "project",
                "primary_name": "LongBudget",
                "aliases": [
                    "A" * 320 + "one",
                    "B" * 320 + "two",
                    "C" * 320 + "three",
                    "D" * 320 + "four",
                ],
                "attributes": {},
                "relationships": [],
            }
        ]
        _save_graph(graph, isolated_data_dir)
        expanded = expand_query_with_entity_graph("LongBudget needle")

        assert len(expanded) <= MAX_FTS_MATCH_QUERY_CHARS
        assert len(expanded.split()) <= MAX_FTS_MATCH_QUERY_TOKENS
        assert _parentheses_balanced(expanded)
        assert "LongBudget" in expanded
        assert "needle" in expanded
        assert "A" * 320 in expanded
        assert "D" * 320 not in expanded
        assert expanded.count('"') % 2 == 0
