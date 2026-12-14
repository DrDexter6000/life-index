from tools.lib.c8_documents import C8_DOCUMENTS
from tools.user_profile.write import write_user_profile
from tests.unit.steward_test_support import first_write_payload


def test_user_profile_write_is_independent_of_other_documents(isolated_data_dir, monkeypatch):
    from pathlib import Path
    import tools.lib.entity_graph as graph

    def forbidden(*args, **kwargs):
        raise AssertionError("profile write accessed the entity graph")

    monkeypatch.setattr(graph, "load_entity_graph", forbidden)
    (isolated_data_dir / "alfred.md").mkdir()
    (isolated_data_dir / "entity_graph.yaml").mkdir()
    body = "## identity\n## preferences\n## wellbeing\n## focus"
    result = write_user_profile(first_write_payload(body))
    assert result["schema_version"] == "m16.user_profile.v1"
    assert result["success"]
    raw = Path(result["path"]).read_text(encoding="utf-8")
    assert "self_entity_id" not in raw and "alfred" not in raw
    assert set(C8_DOCUMENTS) == {"steward", "user_profile"}
