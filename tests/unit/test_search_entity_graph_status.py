"""
Tests for entity_graph_status in search response (Round 10, T1.2).

Validates D4: search output exposes whether entity graph is
initialized, with suggested_action when missing.
"""

from pathlib import Path
from unittest.mock import patch

import pytest

from tools.lib.index_freshness import FreshnessReport


@pytest.fixture(autouse=True)
def _mock_fresh_index_state():
    fresh_report = FreshnessReport(
        fts_fresh=True,
        vector_fresh=True,
        overall_fresh=True,
        issues=[],
    )
    with patch("tools.lib.index_freshness.check_full_freshness", return_value=fresh_report):
        with patch("tools.lib.pending_writes.has_pending", return_value=False):
            yield


class TestEntityGraphStatus:
    """Verify entity_graph_status appears in search response."""

    def test_missing_graph_returns_not_initialized(self, isolated_data_dir: Path) -> None:
        """When entity_graph.yaml doesn't exist, status = not_initialized."""
        from tools.lib.entity_graph import check_graph_status

        graph_path = isolated_data_dir / "entity_graph.yaml"
        status = check_graph_status(graph_path)

        assert status["status"] == "not_initialized"
        assert status["suggested_action"] is not None
        assert (
            status["suggested_action"]["command"]
            == "life-index entity build --from-journals --preview --json"
        )

    def test_empty_graph_returns_empty(self, isolated_data_dir: Path) -> None:
        """When entity_graph.yaml exists but has empty entities list."""
        from tools.lib.entity_graph import check_graph_status

        graph_path = isolated_data_dir / "entity_graph.yaml"
        graph_path.parent.mkdir(parents=True, exist_ok=True)
        graph_path.write_text("entities: []\n", encoding="utf-8")

        status = check_graph_status(graph_path)
        assert status["status"] == "empty"
        assert status["suggested_action"] is not None

    def test_populated_graph_returns_initialized(self, isolated_data_dir: Path) -> None:
        """When graph has entities, status = initialized, no suggested_action."""
        from tools.lib.entity_graph import check_graph_status

        graph_path = isolated_data_dir / "entity_graph.yaml"
        graph_path.parent.mkdir(parents=True, exist_ok=True)
        graph_path.write_text(
            "entities:\n"
            "  - id: e1\n"
            "    type: actor\n"
            "    primary_name: 晴岚\n"
            "    aliases: []\n"
            "    attributes:\n"
            "      kind: human\n"
            "    relationships: []\n",
            encoding="utf-8",
        )

        status = check_graph_status(graph_path)
        assert status["status"] == "initialized"
        assert status["suggested_action"] is None
        assert status["entity_count"] == 1

    def test_search_response_includes_status(self, isolated_data_dir: Path) -> None:
        """Search response dict must contain entity_graph_status field."""
        from tools.search_journals.core import hierarchical_search

        # Ensure no graph exists
        graph_path = isolated_data_dir / "entity_graph.yaml"
        assert not graph_path.exists()

        result = hierarchical_search(
            query="测试",
            level=1,
            use_index=False,
            semantic=False,
        )

        assert "entity_graph_status" in result
        assert result["entity_graph_status"]["status"] == "not_initialized"

    def test_corrupt_yaml_returns_invalid_with_audit_suggestion(
        self, isolated_data_dir: Path
    ) -> None:
        from tools.lib.entity_graph import check_graph_status

        graph_path = isolated_data_dir / "entity_graph.yaml"
        graph_path.write_text(
            "entities:\n  - id: a\n    type: actor\n   bad_indent: [\n",
            encoding="utf-8",
        )

        status = check_graph_status(graph_path)
        assert status["status"] == "invalid"
        assert status["entity_count"] == 0
        assert status["error"]
        assert status["suggested_action"]["command"] == "life-index entity audit --json"
        assert "build --from-journals" not in status["suggested_action"]["command"]

    def test_legacy_schema_returns_invalid_with_normalize_suggestion(
        self, isolated_data_dir: Path
    ) -> None:
        from tools.lib.entity_graph import check_graph_status

        graph_path = isolated_data_dir / "entity_graph.yaml"
        graph_path.write_text(
            "entities:\n  - id: p1\n    type: person\n    primary_name: 老王\n",
            encoding="utf-8",
        )

        status = check_graph_status(graph_path)
        assert status["status"] == "invalid"
        assert (
            status["suggested_action"]["command"]
            == "life-index entity maintain --normalize --preview --json"
        )

    def test_alias_conflict_is_invalid_but_serves_degraded_entities(
        self, isolated_data_dir: Path
    ) -> None:
        import yaml

        from tools.lib.entity_graph import check_graph_status

        graph_path = isolated_data_dir / "entity_graph.yaml"
        entities = [
            {"id": "p1", "type": "actor", "primary_name": "张三", "aliases": ["小李"]},
            {"id": "p2", "type": "actor", "primary_name": "李四", "aliases": ["小李"]},
            {"id": "p3", "type": "actor", "primary_name": "苏晴", "aliases": ["晴晴"]},
        ]
        graph_path.write_text(
            yaml.safe_dump({"entities": entities}, allow_unicode=True), encoding="utf-8"
        )

        status = check_graph_status(graph_path)
        assert status["status"] == "invalid"
        assert status["serving_status"] == "degraded"
        assert status["entity_count"] == 3
        assert status["suggested_action"]["command"] == "life-index entity audit --json"

    def test_primary_alias_overlap_is_invalid_and_degraded(
        self, isolated_data_dir: Path
    ) -> None:
        import yaml

        from tools.lib.entity_graph import check_graph_status

        graph_path = isolated_data_dir / "entity_graph.yaml"
        entities = [
            {"id": "p1", "type": "actor", "primary_name": "小李", "aliases": []},
            {"id": "p2", "type": "actor", "primary_name": "李四", "aliases": ["小李"]},
        ]
        graph_path.write_text(
            yaml.safe_dump({"entities": entities}, allow_unicode=True), encoding="utf-8"
        )

        status = check_graph_status(graph_path)
        assert status["status"] == "invalid"
        assert status["serving_status"] == "degraded"
        assert status["entity_count"] == 2
        assert status["suggested_action"]["command"] == "life-index entity audit --json"
