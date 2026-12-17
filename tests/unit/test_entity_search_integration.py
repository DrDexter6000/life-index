#!/usr/bin/env python3

from pathlib import Path


def _entity_graph_payload() -> list[dict]:
    return [
        {
            "id": "author-self",
            "type": "actor",
            "primary_name": "我",
            "aliases": ["作者", "自己"],
            "relationships": [],
        },
        {
            "id": "mama",
            "type": "actor",
            "primary_name": "妈妈",
            "aliases": ["老妈", "婆婆", "王阿姨"],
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
            "relationships": [{"target": "author-self", "relation": "child_of"}],
        },
        {
            "id": "chongqing",
            "type": "place",
            "primary_name": "重庆",
            "aliases": ["Chongqing", "山城", "老家"],
            "relationships": [],
        },
        {
            "id": "life-index",
            "type": "project",
            "primary_name": "Life Index",
            "aliases": ["LobsterAI Journal", "日志系统"],
            "relationships": [],
        },
    ]


class TestEntityQueryExpansion:
    def test_alias_expansion(self, isolated_data_dir: Path) -> None:
        from tools.lib.entity_graph import save_entity_graph
        from tools.search_journals.core import expand_query_with_entity_graph

        save_entity_graph(_entity_graph_payload(), isolated_data_dir / "entity_graph.yaml")

        expanded = expand_query_with_entity_graph("婆婆")

        assert "妈妈" in expanded
        assert "老妈" in expanded
        assert "王阿姨" in expanded

    def test_relationship_resolution(self, isolated_data_dir: Path) -> None:
        from tools.lib.entity_graph import save_entity_graph
        from tools.search_journals.core import expand_query_with_entity_graph

        save_entity_graph(_entity_graph_payload(), isolated_data_dir / "entity_graph.yaml")

        expanded = expand_query_with_entity_graph("晴岚的奶奶")

        assert "妈妈" in expanded
        assert "婆婆" in expanded
        assert "王阿姨" in expanded

    def test_relationship_resolution_uses_names_not_hardcoded_ids(
        self, isolated_data_dir: Path
    ) -> None:
        from tools.lib.entity_graph import save_entity_graph
        from tools.search_journals.core import expand_query_with_entity_graph

        payload = _entity_graph_payload()
        payload[2]["id"] = "child-001"
        payload[1]["relationships"][1]["target"] = "child-001"

        save_entity_graph(payload, isolated_data_dir / "entity_graph.yaml")

        expanded = expand_query_with_entity_graph("晴岚的奶奶")

        assert "妈妈" in expanded
        assert "婆婆" in expanded
        assert "王阿姨" in expanded

    def test_child_relationship_resolution(self, isolated_data_dir: Path) -> None:
        from tools.lib.entity_graph import save_entity_graph
        from tools.search_journals.core import expand_query_with_entity_graph

        save_entity_graph(_entity_graph_payload(), isolated_data_dir / "entity_graph.yaml")

        expanded = expand_query_with_entity_graph("我女儿")

        assert "晴岚" in expanded
        assert "圆圆" in expanded

    def test_place_alias(self, isolated_data_dir: Path) -> None:
        from tools.lib.entity_graph import save_entity_graph
        from tools.search_journals.core import expand_query_with_entity_graph

        save_entity_graph(_entity_graph_payload(), isolated_data_dir / "entity_graph.yaml")

        expanded = expand_query_with_entity_graph("老家的照片")

        assert "重庆" in expanded
        assert "山城" in expanded

    def test_project_alias(self, isolated_data_dir: Path) -> None:
        from tools.lib.entity_graph import save_entity_graph
        from tools.search_journals.core import expand_query_with_entity_graph

        save_entity_graph(_entity_graph_payload(), isolated_data_dir / "entity_graph.yaml")

        expanded = expand_query_with_entity_graph("LobsterAI Journal")

        assert "Life Index" in expanded
        assert "日志系统" in expanded

    def test_no_entity_match_passthrough(self, isolated_data_dir: Path) -> None:
        from tools.search_journals.core import expand_query_with_entity_graph

        expanded = expand_query_with_entity_graph("完全陌生的查询")

        assert expanded == "完全陌生的查询"

    def test_expansion_merged_with_original(self, isolated_data_dir: Path) -> None:
        from tools.lib.entity_graph import save_entity_graph
        from tools.search_journals.core import expand_query_with_entity_graph

        save_entity_graph(_entity_graph_payload(), isolated_data_dir / "entity_graph.yaml")

        expanded = expand_query_with_entity_graph("婆婆 照片")

        assert "照片" in expanded
        assert "婆婆" in expanded
        assert "妈妈" in expanded


def _write_journal(
    data_dir: Path,
    *,
    date: str,
    title: str,
    body: str,
    seq: int = 1,
) -> Path:
    year, month, _day = date.split("-")
    month_dir = data_dir / "Journals" / year / month
    month_dir.mkdir(parents=True, exist_ok=True)
    journal = month_dir / f"life-index_{date}_{seq:03d}.md"
    journal.write_text(
        f"---\ntitle: {title}\ndate: {date}\ntopic: [work]\n---\n\n{body}\n",
        encoding="utf-8",
    )
    return journal


def _balanced(text: str) -> bool:
    depth = 0
    for char in text:
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        if depth < 0:
            return False
    return depth == 0


class TestEntityExpansionRealFts5:
    """Real SQLite FTS5 integration for widened entity expansions."""

    def test_three_entities_over_token_budget_runs_clean_fts5(
        self, isolated_data_dir: Path, caplog
    ) -> None:
        import logging

        from tools.lib.entity_graph import save_entity_graph
        from tools.lib.fts_search import MAX_FTS_MATCH_QUERY_TOKENS
        from tools.lib.search_index import update_index
        from tools.search_journals.core import (
            expand_query_with_entity_graph,
            hierarchical_search,
        )

        graph = [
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
        save_entity_graph(graph, isolated_data_dir / "entity_graph.yaml")
        _write_journal(
            isolated_data_dir,
            date="2026-04-01",
            title="Multi Entity Entry",
            body="EntityOne EntityTwo EntityThree keywordone keywordtwo happened today.",
        )
        assert update_index(incremental=False)["success"] is True

        query = "EntityOne EntityTwo EntityThree keywordone keywordtwo"
        expanded = expand_query_with_entity_graph(query)
        assert len(expanded.split()) <= MAX_FTS_MATCH_QUERY_TOKENS
        assert _balanced(expanded)

        with caplog.at_level(logging.ERROR):
            result = hierarchical_search(query=query, level=3, fts_min_relevance=0)

        assert result["success"] is True
        assert "fts5: syntax error" not in caplog.text.lower()
        assert "FTS query failed" not in caplog.text
        titles = {item.get("title") for item in result["merged_results"]}
        assert "Multi Entity Entry" in titles
        assert not result["performance"].get("fts_error")
        assert any(item.get("source") == "fts_index" for item in result["l3_results"])

    def test_over_1024_char_expansion_trims_aliases_and_matches_fts5(
        self, isolated_data_dir: Path, caplog
    ) -> None:
        import logging

        from tools.lib.entity_graph import save_entity_graph
        from tools.lib.fts_search import MAX_FTS_MATCH_QUERY_CHARS
        from tools.lib.search_index import update_index
        from tools.search_journals.core import (
            expand_query_with_entity_graph,
            hierarchical_search,
        )

        graph = [
            {
                "id": "long-budget",
                "type": "project",
                "primary_name": "LongBudget",
                "aliases": [
                    "A" * 340 + "one",
                    "B" * 340 + "two",
                    "C" * 340 + "three",
                    "D" * 340 + "four",
                ],
                "attributes": {},
                "relationships": [],
            }
        ]
        save_entity_graph(graph, isolated_data_dir / "entity_graph.yaml")
        _write_journal(
            isolated_data_dir,
            date="2026-04-02",
            title="Long Budget Entry",
            body="LongBudget targetword daily note.",
        )
        assert update_index(incremental=False)["success"] is True

        query = "LongBudget targetword"
        expanded = expand_query_with_entity_graph(query)
        assert len(expanded) <= MAX_FTS_MATCH_QUERY_CHARS
        assert _balanced(expanded)
        assert "LongBudget" in expanded
        assert "targetword" in expanded

        with caplog.at_level(logging.ERROR):
            result = hierarchical_search(query=query, level=3, fts_min_relevance=0)

        assert result["success"] is True
        assert "fts5: syntax error" not in caplog.text.lower()
        titles = {item.get("title") for item in result["merged_results"]}
        assert "Long Budget Entry" in titles
        assert any(item.get("source") == "fts_index" for item in result["l3_results"])

    def test_multi_word_and_special_aliases_are_safe_and_match_real_fts5(
        self, isolated_data_dir: Path, caplog
    ) -> None:
        import logging

        from tools.lib.entity_graph import save_entity_graph
        from tools.lib.search_index import update_index
        from tools.search_journals.core import hierarchical_search

        aliases = [
            "multi word alias",
            "colon:alias",
            "star*alias",
            'quote"alias',
            "dash-alias",
            "dot.alias",
            "paren(alias)",
        ]
        graph = [
            {
                "id": "core-project",
                "type": "project",
                "primary_name": "CoreProject",
                "aliases": aliases,
                "attributes": {},
                "relationships": [],
            }
        ]
        save_entity_graph(graph, isolated_data_dir / "entity_graph.yaml")
        for index, alias in enumerate(aliases, start=1):
            _write_journal(
                isolated_data_dir,
                date=f"2026-04-{index + 10:02d}",
                title=f"Alias Entry {index}",
                body=f"Here is {alias} exactly marker{index}.",
            )
        assert update_index(incremental=False)["success"] is True

        with caplog.at_level(logging.ERROR):
            for index, alias in enumerate(aliases, start=1):
                result = hierarchical_search(
                    query=f"{alias} marker{index}",
                    level=3,
                    fts_min_relevance=0,
                )
                assert result["success"] is True
                titles = {item.get("title") for item in result["merged_results"]}
                assert f"Alias Entry {index}" in titles
                assert any(item.get("source") == "fts_index" for item in result["l3_results"])

        assert "fts5: syntax error" not in caplog.text.lower()
        assert "no such column" not in caplog.text.lower()


class TestL3FallbackEntityExpandedQueries:
    """L3 file-scan fallback must understand entity-expanded boolean strings."""

    def test_search_l3_content_matches_expanded_boolean_query(
        self, isolated_data_dir: Path
    ) -> None:
        from tools.lib.entity_graph import save_entity_graph
        from tools.search_journals.core import expand_query_with_entity_graph
        from tools.search_journals.l3_content import search_l3_content

        save_entity_graph(_entity_graph_payload(), isolated_data_dir / "entity_graph.yaml")
        _write_journal(
            isolated_data_dir,
            date="2026-04-05",
            title="重庆旧事",
            body="在重庆发生过的事，那天很开心。",
        )

        expanded = expand_query_with_entity_graph("在重庆发生过的事")
        assert " AND " in expanded
        assert " OR " in expanded

        results = search_l3_content(expanded)
        assert "重庆旧事" in {item["title"] for item in results}

    def test_pipeline_l3_fallback_uses_original_and_expanded_queries(
        self, isolated_data_dir: Path
    ) -> None:
        from unittest.mock import patch

        from tools.lib.entity_graph import save_entity_graph
        from tools.search_journals.core import expand_query_with_entity_graph
        from tools.search_journals.keyword_pipeline import run_keyword_pipeline

        save_entity_graph(_entity_graph_payload(), isolated_data_dir / "entity_graph.yaml")
        _write_journal(
            isolated_data_dir,
            date="2026-04-06",
            title="重庆旧事",
            body="在重庆发生过的事，那天很开心。",
        )

        original_query = "在重庆发生过的事"
        expanded = expand_query_with_entity_graph(original_query)
        with (
            patch(
                "tools.search_journals.keyword_pipeline.search_l2_metadata",
                return_value={"results": [], "truncated": False, "total_available": 0},
            ),
            patch("tools.lib.search_index.search_fts", return_value=[]),
        ):
            _, _, l3_results, _, _, _ = run_keyword_pipeline(
                query=expanded,
                entity_expanded=True,
                fallback_query=original_query,
                use_index=True,
                fts_min_relevance=0,
                index_signature_current=True,
            )

        assert "重庆旧事" in {item["title"] for item in l3_results}

    def test_pipeline_l3_fallback_without_original_query_still_matches(
        self, isolated_data_dir: Path
    ) -> None:
        from unittest.mock import patch

        from tools.lib.entity_graph import save_entity_graph
        from tools.search_journals.core import expand_query_with_entity_graph
        from tools.search_journals.keyword_pipeline import run_keyword_pipeline

        save_entity_graph(_entity_graph_payload(), isolated_data_dir / "entity_graph.yaml")
        _write_journal(
            isolated_data_dir,
            date="2026-04-07",
            title="山城旧事",
            body="在山城发生过的事，同样很开心。",
        )

        expanded = expand_query_with_entity_graph("在重庆发生过的事")
        with (
            patch(
                "tools.search_journals.keyword_pipeline.search_l2_metadata",
                return_value={"results": [], "truncated": False, "total_available": 0},
            ),
            patch("tools.lib.search_index.search_fts", return_value=[]),
        ):
            _, _, l3_results, _, _, _ = run_keyword_pipeline(
                query=expanded,
                entity_expanded=True,
                use_index=True,
                fts_min_relevance=0,
                index_signature_current=True,
            )

        assert "山城旧事" in {item["title"] for item in l3_results}

    def test_hierarchical_search_passes_pre_expansion_query_for_fallback(
        self, isolated_data_dir: Path
    ) -> None:
        from unittest.mock import patch

        from tools.lib.entity_graph import save_entity_graph
        from tools.search_journals.core import hierarchical_search

        save_entity_graph(_entity_graph_payload(), isolated_data_dir / "entity_graph.yaml")
        captured: dict = {}

        def recording_pipeline(**kwargs):
            captured.update(kwargs)
            return (
                [],
                [],
                [],
                False,
                0,
                {"l1_time_ms": 0.0, "l2_time_ms": 0.0, "l3_time_ms": 0.0},
            )

        with patch(
            "tools.search_journals.core.run_keyword_pipeline", side_effect=recording_pipeline
        ):
            hierarchical_search(query="在重庆发生过的事", level=3)

        assert captured["entity_expanded"] is True
        assert captured["fallback_query"] == "在重庆发生过的事"
        assert "AND" in captured["query"]
        assert captured["query"] != captured["fallback_query"]
