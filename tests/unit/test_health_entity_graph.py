"""
Tests for health check detecting missing entity graph (Round 10, T1.3).

Validates D6: life-index health emits entity_graph_missing event
when entity_graph.yaml doesn't exist or is empty.
"""

from pathlib import Path


class TestHealthEntityGraphCheck:
    """Verify health check detects missing entity graph."""

    def test_missing_graph_emits_warning(self, isolated_data_dir: Path) -> None:
        """Graph not existing → entity_graph check status=warning."""
        from tools.__main__ import _check_entity_graph

        graph_path = isolated_data_dir / "entity_graph.yaml"
        check = _check_entity_graph(graph_path)

        assert check["name"] == "entity_graph"
        assert check["status"] == "warning"
        assert check["has_self_anchor"] is False
        assert check["self_entity_id"] is None
        assert (
            "not found" in check.get("issue", "").lower()
            or "not_initialized" in check.get("issue", "").lower()
        )

    def test_empty_graph_emits_warning(self, isolated_data_dir: Path) -> None:
        """Graph exists but empty → warning."""
        from tools.__main__ import _check_entity_graph

        graph_path = isolated_data_dir / "entity_graph.yaml"
        graph_path.parent.mkdir(parents=True, exist_ok=True)
        graph_path.write_text("entities: []\n", encoding="utf-8")

        check = _check_entity_graph(graph_path)
        assert check["status"] == "warning"
        assert check["has_self_anchor"] is False
        assert check["self_entity_id"] is None

    def test_populated_graph_is_ok(self, isolated_data_dir: Path) -> None:
        """Graph with entities → status=ok."""
        from tools.__main__ import _check_entity_graph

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

        check = _check_entity_graph(graph_path)
        assert check["status"] == "ok"
        assert check["has_self_anchor"] is False
        assert check["self_entity_id"] is None

    def test_populated_graph_reports_self_anchor(self, isolated_data_dir: Path) -> None:
        """Graph with attributes.self=True exposes lightweight self-anchor fields."""
        from tools.health import _check_entity_graph

        graph_path = isolated_data_dir / "entity_graph.yaml"
        graph_path.parent.mkdir(parents=True, exist_ok=True)
        graph_path.write_text(
            "entities:\n"
            "  - id: actor-self\n"
            "    type: actor\n"
            "    primary_name: Author\n"
            "    aliases: []\n"
            "    attributes:\n"
            "      kind: human\n"
            "      self: true\n"
            "    relationships: []\n",
            encoding="utf-8",
        )

        check = _check_entity_graph(graph_path)
        assert check["status"] == "ok"
        assert check["has_self_anchor"] is True
        assert check["self_entity_id"] == "actor-self"

    def test_missing_pyyaml_still_returns_degraded_diagnostics(
        self, isolated_data_dir: Path, monkeypatch
    ) -> None:
        """Missing PyYAML must degrade cleanly for both missing and existing graphs."""
        import sys

        from tools.health import _check_entity_graph

        monkeypatch.setitem(sys.modules, "yaml", None)
        monkeypatch.delitem(sys.modules, "tools.lib.entity_graph", raising=False)
        monkeypatch.delitem(sys.modules, "tools.entity.audit", raising=False)

        missing_path = isolated_data_dir / "entity_graph.yaml"
        missing_check = _check_entity_graph(missing_path)
        assert missing_check["status"] == "warning"
        assert missing_check["has_self_anchor"] is False
        assert missing_check["self_entity_id"] is None
        assert missing_check["maintenance"]["traffic_light"] == "yellow"

        missing_path.parent.mkdir(parents=True, exist_ok=True)
        missing_path.write_text("entities: []\n", encoding="utf-8")
        present_check = _check_entity_graph(missing_path)
        assert present_check["status"] == "warning"
        assert present_check["has_self_anchor"] is None
        assert present_check["self_entity_id"] is None
        assert present_check["maintenance"]["traffic_light"] == "red"
